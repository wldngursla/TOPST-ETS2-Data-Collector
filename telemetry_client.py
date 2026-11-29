"""Read the documented Funbit ETS2/ATS Telemetry Server 3.2.5 API."""

import json
import math
import threading
import time
from dataclasses import dataclass
from urllib.request import ProxyHandler, Request, build_opener


def number(value, name, low=-math.inf, high=math.inf):
    if type(value) not in (int, float) or not low <= value <= high or not math.isfinite(value):
        raise ValueError(f"{name}: 유효한 숫자가 필요합니다")
    return float(value)


@dataclass(frozen=True)
class Telemetry:
    connected: bool
    paused: bool
    speed: float = 0.0
    game_steer: float | None = None
    user_steer: float | None = None
    throttle: float = 0.0
    brake: float = 0.0
    rpm: int = 0
    gear: int = 0


def parse_telemetry(payload):
    game = payload.get("game") if isinstance(payload, dict) else None
    if not isinstance(game, dict) or any(type(game.get(k)) is not bool for k in ("connected", "paused")):
        raise ValueError("game.connected / game.paused가 불리언이어야 합니다")
    connected, paused = game["connected"], game["paused"]
    if not connected or paused:
        return Telemetry(connected, paused)
    truck = payload.get("truck")
    if not isinstance(truck, dict):
        raise ValueError("truck 정보가 없습니다")

    def steer(key):
        return number(truck[key], f"truck.{key}", -1, 1) if key in truck else None

    gear = truck.get("gear", 0)
    if type(gear) is not int:
        raise ValueError("truck.gear가 정수가 아닙니다")
    return Telemetry(
        connected, paused, number(truck.get("speed"), "truck.speed"),
        steer("gameSteer"), steer("userSteer"),
        number(truck.get("gameThrottle", 0), "truck.gameThrottle", 0, 1),
        number(truck.get("gameBrake", 0), "truck.gameBrake", 0, 1),
        int(number(truck.get("engineRpm", 0), "truck.engineRpm", 0)),
        gear,
    )


@dataclass(frozen=True)
class Reading:
    data: Telemetry | None = None
    received_at: float = 0.0
    received_ms: int = 0
    changed_at: float = 0.0
    interval_ms: float = 0.0
    varied: bool = False
    problem: str = "Telemetry 응답 대기 중"


class TelemetryClient(threading.Thread):
    def __init__(self, url, period, timeout):
        super().__init__(name="funbit-http", daemon=True)
        self.url = url
        self.period = period
        self.timeout = timeout
        self.finished = threading.Event()
        self.latest = Reading()

    def run(self):
        opener = build_opener(ProxyHandler({}))
        previous = None
        last_received = changed_at = 0.0
        varied = False
        while not self.finished.is_set():
            started = time.monotonic()
            try:
                request = Request(self.url, headers={"Accept": "application/json", "Cache-Control": "no-cache"})
                with opener.open(request, timeout=self.timeout) as response:
                    raw = response.read(1024 * 1024 + 1)
                if len(raw) > 1024 * 1024:
                    raise ValueError("Telemetry 응답이 너무 큽니다")
                payload = json.loads(raw)
                data = parse_telemetry(payload)
                received = time.monotonic()
                received_ms = time.time_ns() // 1_000_000
                if not data.connected or data.paused:
                    previous, varied = None, False
                elif payload != previous:
                    varied = previous is not None or varied
                    previous, changed_at = payload, received
                self.latest = Reading(
                    data, received, received_ms, changed_at,
                    (received - last_received) * 1000 if last_received else 0,
                    varied, "",
                )
                last_received = received
            except (OSError, ValueError, OverflowError, RecursionError) as error:
                previous, varied, last_received = None, False, 0.0
                self.latest = Reading(problem=f"Telemetry 오류 ({type(error).__name__}): {error}")
            self.finished.wait(max(0, started + self.period - time.monotonic()))
