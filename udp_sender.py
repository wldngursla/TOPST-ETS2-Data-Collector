"""Schedule live UDP packets independently of Funbit HTTP and the GUI."""

import ipaddress
import json
import logging
import queue
import socket
import threading
import time
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from steering_input import Calibration
from telemetry_client import Reading, TelemetryClient, number


@dataclass(frozen=True)
class Settings:
    destination_ip: str = "192.168.0.101"
    destination_port: int = 10020
    telemetry_url: str = "http://127.0.0.1:25555/api/ets2/telemetry"
    send_hz: int = 60
    poll_hz: int = 60
    stale_ms: int = 250
    unchanged_ms: int = 1000
    label_scale: float = 127
    source: str = "gameSteer"
    minimum: float = -1
    center: float = 0
    maximum: float = 1
    invert: bool = True
    gamepad_axis: int = 0
    debug: bool = False
    always_on_top: bool = False

    def __post_init__(self):
        ip = ipaddress.IPv4Address(self.destination_ip)
        if ip.is_unspecified or ip.is_multicast or int(ip) == 0xFFFFFFFF:
            raise ValueError("D3-G의 유니캐스트 IPv4 주소를 입력하세요")
        url = urlsplit(self.telemetry_url)
        if url.scheme != "http" or url.hostname not in ("localhost", "127.0.0.1") or url.username or url.password or url.fragment:
            raise ValueError("Telemetry URL은 PC1의 http://127.0.0.1 또는 localhost를 사용하세요")
        if url.port == 0:
            raise ValueError("Telemetry 포트는 1 이상이어야 합니다")
        for key, low, high in (("destination_port", 1, 65535), ("send_hz", 1, 120),
                               ("poll_hz", 1, 120), ("stale_ms", 50, 1000),
                               ("unchanged_ms", 250, 5000), ("gamepad_axis", 0, 64)):
            if type(getattr(self, key)) is not int:
                raise ValueError(f"{key}: 정수가 필요합니다")
            number(getattr(self, key), key, low, high)
        if self.source not in ("gameSteer", "userSteer", "gamepad"):
            raise ValueError("알 수 없는 조향 소스입니다")
        for flag in ("invert", "debug", "always_on_top"):
            if type(getattr(self, flag)) is not bool:
                raise ValueError(f"{flag}: 불리언이 필요합니다")
        number(self.label_scale, "label_scale", 1, 127)
        self.calibration()

    def calibration(self):
        return Calibration(
            number(self.minimum, "최소", -1, 1),
            number(self.center, "중립", -1, 1),
            number(self.maximum, "최대", -1, 1),
            self.invert,
        )


@dataclass(frozen=True)
class InputState:
    reading: Reading
    raw: float | None = None
    label: float | None = None
    problem: str = ""


def check_input(settings, calibration, reading, pad, now):
    data = reading.data
    if data is None:
        return InputState(reading, problem=reading.problem)
    if not data.connected:
        return InputState(reading, problem="ETS2 연결 끊김")
    if data.paused:
        return InputState(reading, problem="ETS2 일시정지")
    if (now - reading.received_at) * 1000 > settings.stale_ms:
        return InputState(reading, problem="최근 Telemetry HTTP 응답 없음")
    if settings.source == "gamepad":
        raw = pad[0] if pad and (now - pad[1]) * 1000 <= settings.stale_ms else None
    else:
        raw = data.game_steer if settings.source == "gameSteer" else data.user_steer
    if raw is None:
        return InputState(reading, problem=f"조향 입력 없음 ({settings.source})")
    try:
        label = calibration.map(raw, settings.label_scale)
    except ValueError as error:
        return InputState(reading, problem=str(error))
    if not reading.varied or (now - reading.changed_at) * 1000 > settings.unchanged_ms:
        return InputState(reading, raw, label, "Telemetry 변화 확인 필요")
    return InputState(reading, raw, label)


def packet_for(state, seq, collect_on, timestamp_ms):
    data = state.reading.data
    return {
        "seq": seq, "timestamp_ms": timestamp_ms, "collect_on": collect_on,
        "joystick_x": state.label, "joystick_x_raw": state.raw,
        "speed_kmh": data.speed if data else None,
        "throttle": data.throttle if data else None, "brake": data.brake if data else None,
        "rpm": data.rpm if data else None, "gear": data.gear if data else None,
        "paused": data.paused if data else None,
    }


@dataclass(frozen=True)
class Status:
    active: bool = False
    sent: int = 0
    errors: int = 0
    started: float = 0
    started_at: str = ""
    message: str = "대기 중"
    log_path: str = ""


class Collector(threading.Thread):
    def __init__(self, settings, logs: Path):
        super().__init__(name="udp-collector", daemon=True)
        self.settings = settings
        self.logs = logs
        self.calibration = settings.calibration()
        self.telemetry = TelemetryClient(settings.telemetry_url, 1 / settings.poll_hz, 0.3)
        self.commands = queue.Queue()
        self.gamepad_sample = None
        self.status = Status()
        self.seq = 0
        self.log_file = None
        self.session = {}

    def preview(self):
        return check_input(
            self.settings, self.calibration, self.telemetry.latest,
            self.gamepad_sample, time.monotonic(),
        )

    def send(self, sock, state, active):
        self.seq += 1
        packet = packet_for(state, self.seq, active, time.time_ns() // 1_000_000)
        encoded = json.dumps(packet, allow_nan=False, separators=(",", ":")).encode("utf-8")
        error_text = ""
        try:
            sock.sendto(encoded, (self.settings.destination_ip, self.settings.destination_port))
        except OSError as error:
            error_text = str(error)
        if self.settings.debug:
            print(encoded.decode("utf-8"), flush=True)
        self.status = replace(
            self.status,
            sent=self.status.sent + int(not error_text),
            errors=self.status.errors + int(bool(error_text)),
            message=f"UDP 오류: {error_text}" if error_text else f"PC UDP 송신 성공 (D3-G ACK 없음)",
        )
        if self.log_file:
            record = {
                **self.session, **packet, "udp_sent": not error_text, "udp_error": error_text,
                "telemetry_received_ms": state.reading.received_ms or None,
                "telemetry_connected": state.reading.data.connected if state.reading.data else None,
                "telemetry_status": state.problem or "ok",
            }
            try:
                self.log_file.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
            except OSError as error:
                logging.error("로컬 로그 저장 실패: %s", error)
                return "로컬 로그 저장 실패"
        return error_text

    def stop_collection(self, sock, state, reason):
        if not self.status.active:
            return
        try:
            for attempt in range(3):
                if attempt:
                    time.sleep(0.015)
                self.send(sock, state, False)
        finally:
            if self.log_file:
                self.log_file.close()
                self.log_file = None
        logging.info("%s", reason)
        self.status = replace(self.status, active=False, message=reason)

    def start_collection(self, session, state):
        if self.status.active:
            return
        if state.problem:
            logging.warning("START 거부: %s", state.problem)
            self.status = replace(self.status, message=f"START 거부: {state.problem}")
            return
        now = datetime.now().astimezone()
        path = self.logs / f"pc1_{now:%Y%m%d_%H%M%S_%f}.jsonl"
        try:
            self.logs.mkdir(parents=True, exist_ok=True)
            self.log_file = path.open("x", encoding="utf-8", buffering=1)
        except OSError as error:
            logging.error("로그 파일을 열 수 없습니다: %s", error)
            self.status = replace(self.status, message=f"로그 파일 오류: {error}")
            return
        self.session = {**session, "steering_source": self.settings.source}
        self.status = Status(True, started=time.monotonic(), started_at=now.isoformat(timespec="seconds"),
                             message="수집 시작", log_path=str(path))

    def run(self):
        period = 1 / self.settings.send_hz
        deadline = time.monotonic()
        self.telemetry.start()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.setblocking(False)
                while True:
                    try:
                        cmd, arg = self.commands.get(timeout=max(0, deadline - time.monotonic()))
                    except queue.Empty:
                        cmd, arg = "tick", None
                    state = self.preview()
                    if cmd in ("stop", "close"):
                        self.stop_collection(sock, state, "수집 종료")
                        if cmd == "close":
                            break
                    elif cmd == "start":
                        self.start_collection(arg, state)
                        deadline = time.monotonic()
                    if time.monotonic() >= deadline:
                        if self.status.active:
                            if state.problem:
                                self.stop_collection(sock, state, f"자동 정지: {state.problem}")
                            elif error := self.send(sock, state, True):
                                self.stop_collection(sock, state, f"자동 정지: {error}")
                        deadline += period
                        if deadline <= time.monotonic():
                            deadline = time.monotonic() + period
        except OSError as error:
            logging.exception("수집 작업 오류")
            self.status = replace(self.status, active=False, message=f"수집 작업 오류: {error}")
        finally:
            self.telemetry.finished.set()
            if self.log_file:
                self.log_file.close()
                self.log_file = None
