"""Tkinter interface for the PC1 data collection sender."""

import argparse
import json
import logging
import time
import tkinter as tk
from dataclasses import asdict
from pathlib import Path
from tkinter import messagebox, ttk

from steering_input import Gamepads
from udp_sender import Collector, Settings


ROOT = Path(__file__).resolve().parent
SOURCE_LABELS = {
    "gameSteer": "ETS2 적용 조향 (gameSteer)",
    "userSteer": "ETS2 원시 조작 (userSteer)",
    "gamepad": "게임패드 / 조이스틱",
}
FIELDS = (
    ("destination_ip", "D3-G IPv4", str), ("destination_port", "UDP 포트", int),
    ("telemetry_url", "Funbit URL", str), ("send_hz", "UDP Hz", int),
    ("poll_hz", "HTTP Hz", int), ("stale_ms", "응답 유효 시간 ms", int),
    ("unchanged_ms", "동일 데이터 제한 ms", int), ("label_scale", "라벨 최대 크기", float),
    ("minimum", "축 최소", float), ("center", "축 중립", float),
    ("maximum", "축 최대", float), ("gamepad_axis", "게임패드 축 번호", int),
)
FLAGS = (("invert", "방향 반전"), ("debug", "UDP JSON 콘솔 출력"), ("always_on_top", "항상 위"))


def read_settings(directory):
    local = directory / "config.json"
    path = local if local.exists() else directory / "config.example.json"
    return Settings(**json.loads(path.read_text(encoding="utf-8-sig")))


class Application:
    def __init__(self, root, directory, settings, config_error=""):
        self.root = root
        self.directory = directory
        self.settings = settings
        self.collector = None
        self.gamepads = None
        self.bound_id = None
        self.device_ids = {}
        self.pad_problem = ""
        self.closing = False
        self.pending_until = 0.0
        self.fields = {key: tk.StringVar(value=getattr(settings, key)) for key, _, _ in FIELDS}
        self.flags = {key: tk.BooleanVar(value=getattr(settings, key)) for key, _ in FLAGS}
        self.source = tk.StringVar(value=SOURCE_LABELS[settings.source])
        self.device = tk.StringVar()
        self.start_time = tk.StringVar()
        self.signal = tk.StringVar()
        self.packet_status = tk.StringVar()
        self.message = tk.StringVar(value=config_error)
        self.session = tk.StringVar()
        self.split = tk.StringVar(value="train")
        self.driving = tk.StringVar(value="normal")
        self.memo = tk.StringVar()
        self.steer_meter = tk.DoubleVar(value=127)
        root.title("TOPST ETS2 · PC1 Data Collector")
        root.columnconfigure(0, weight=1)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.build_ui()
        if not config_error:
            self.activate(settings, None)
        self.refresh()

    def build_ui(self):
        page = ttk.Frame(self.root, padding=12)
        page.grid(sticky="nsew")
        page.columnconfigure(0, weight=1)
        config = ttk.LabelFrame(page, text="접속 및 조향 설정", padding=8)
        config.grid(row=0, sticky="ew")
        config.columnconfigure(1, weight=1)
        config.columnconfigure(3, weight=1)
        for index, (key, name, _) in enumerate(FIELDS):
            row, side = divmod(index, 2)
            ttk.Label(config, text=name).grid(row=row, column=2 * side, sticky="w", padx=(4, 6))
            ttk.Entry(config, textvariable=self.fields[key], width=27).grid(
                row=row, column=2 * side + 1, sticky="ew", pady=2)
        ttk.Combobox(config, textvariable=self.source, values=list(SOURCE_LABELS.values()),
                     state="readonly", width=26).grid(row=6, column=0, columnspan=2, sticky="ew", pady=3)
        self.device_box = ttk.Combobox(config, textvariable=self.device, state="readonly", width=27)
        self.device_box.grid(row=6, column=2, columnspan=2, sticky="ew", padx=(8, 0))
        ttk.Button(config, text="게임패드 목록", command=self.list_gamepads).grid(row=7, column=0, sticky="w", pady=3)
        for index, (key, name) in enumerate(FLAGS, 1):
            ttk.Checkbutton(config, text=name, variable=self.flags[key]).grid(row=7, column=index, sticky="w")
        self.apply_button = ttk.Button(config, text="설정 적용 및 저장", command=self.apply)
        self.apply_button.grid(row=8, column=0, columnspan=4, sticky="ew", pady=(4, 0))

        live = ttk.LabelFrame(page, text="실시간 검증", padding=8)
        live.grid(row=1, sticky="ew", pady=(8, 0))
        live.columnconfigure(0, weight=1)
        ttk.Label(live, textvariable=self.signal, justify="left").grid(sticky="w")
        ttk.Progressbar(live, maximum=254, variable=self.steer_meter).grid(sticky="ew", pady=3)
        ttk.Label(live, textvariable=self.packet_status, justify="left").grid(sticky="w")

        local = ttk.LabelFrame(page, text="PC 로그 메타데이터 · D3-G 세션은 보드에서 지정", padding=8)
        local.grid(row=2, sticky="ew", pady=(8, 0))
        local.columnconfigure(0, weight=1)
        local.columnconfigure(3, weight=1)
        for column, label in enumerate(("세션 이름", "분할", "주행 종류", "메모")):
            ttk.Label(local, text=label).grid(row=0, column=column, sticky="w")
        ttk.Entry(local, textvariable=self.session, width=20).grid(row=1, column=0, sticky="ew")
        ttk.Combobox(local, textvariable=self.split, values=("train", "val", "test"),
                     state="readonly", width=8).grid(row=1, column=1, padx=4)
        ttk.Combobox(local, textvariable=self.driving, values=("normal", "recovery", "curve"),
                     state="readonly", width=10).grid(row=1, column=2, padx=(0, 4))
        ttk.Entry(local, textvariable=self.memo, width=20).grid(row=1, column=3, sticky="ew")

        control = ttk.Frame(page)
        control.grid(row=3, sticky="ew", pady=8)
        self.start_button = ttk.Button(control, text="START", command=self.start_collection)
        self.start_button.pack(side="left")
        self.stop_button = ttk.Button(control, text="STOP", command=lambda: self.command("stop"))
        self.stop_button.pack(side="left", padx=6)
        ttk.Label(control, textvariable=self.start_time).pack(side="left", padx=4)
        ttk.Label(page, textvariable=self.message, wraplength=600).grid(row=4, sticky="w")

    def list_gamepads(self):
        try:
            if self.gamepads is None:
                self.gamepads = Gamepads()
            else:
                self.gamepads.refresh()
            self.device_ids = {
                f"{pad.get_name()} · ID {ident} · 축 {pad.get_numaxes()}개": ident
                for ident, pad in self.gamepads.devices.items()
            }
            self.device_box.configure(values=list(self.device_ids))
            if self.device.get() not in self.device_ids:
                self.device.set("")
            return True
        except Exception as error:
            logging.warning("게임패드 초기화 실패: %s", error)
            messagebox.showerror("게임패드", f"게임패드 목록을 열 수 없습니다.\n{error}", parent=self.root)
            return False

    def activate(self, settings, device_id):
        if self.collector:
            self.collector.commands.put(("close", None))
        self.settings = settings
        self.bound_id = device_id
        self.root.attributes("-topmost", settings.always_on_top)
        self.collector = Collector(settings, self.directory / "logs")
        self.collector.start()

    def apply(self):
        if self.collector and (self.collector.status.active or time.monotonic() < self.pending_until):
            return
        try:
            source = next(key for key, value in SOURCE_LABELS.items() if value == self.source.get())
            settings = Settings(
                source=source,
                **{key: convert(self.fields[key].get().strip()) for key, _, convert in FIELDS},
                **{key: var.get() for key, var in self.flags.items()},
            )
            device_id = self.device_ids.get(self.device.get()) if source == "gamepad" else None
            if source == "gamepad":
                if device_id is None or self.gamepads is None or device_id not in self.gamepads.devices:
                    raise ValueError("게임패드 목록에서 실제 수동 운전 장치를 선택하세요")
                if settings.gamepad_axis >= self.gamepads.devices[device_id].get_numaxes():
                    raise ValueError("선택한 게임패드에 해당 축이 없습니다")
            local = self.directory / "config.json"
            temp = local.with_suffix(".tmp")
            temp.write_text(json.dumps(asdict(settings), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            temp.replace(local)
        except (ValueError, OSError) as error:
            logging.warning("설정 실패: %s", error)
            messagebox.showerror("설정 오류", str(error), parent=self.root)
        else:
            self.activate(settings, device_id)

    def start_collection(self):
        self.command("start", {
            "session_name": self.session.get().strip(), "split": self.split.get(),
            "driving_type": self.driving.get(), "memo": self.memo.get().strip(),
        })

    def command(self, name, arg=None):
        if self.collector:
            self.pending_until = time.monotonic() + 0.15
            self.collector.commands.put((name, arg))

    def refresh(self):
        if self.closing:
            return
        valid = active = False
        if self.collector:
            if self.gamepads and self.settings.source == "gamepad":
                try:
                    self.collector.gamepad_sample = self.gamepads.poll(self.bound_id, self.settings.gamepad_axis)
                    self.pad_problem = ""
                except self.gamepads.pygame.error as error:
                    self.collector.gamepad_sample = None
                    self.pad_problem = f"장치 오류: {error}"
            state, status = self.collector.preview(), self.collector.status
            data = state.reading.data
            active, valid = status.active, not state.problem and self.collector.is_alive()
            def fmt(value, digits=2):
                return f"{value:.{digits}f}" if value is not None else "—"
            pad = "연결" if self.collector.gamepad_sample else "미연결/미선택"
            self.signal.set(
                f"Funbit {'응답 있음' if data else '응답 없음'} | ETS2 "
                f"{'연결' if data and data.connected else '미연결'} | 일시정지 "
                f"{'예' if data and data.paused else '아니오' if data else '—'}\n"
                f"{SOURCE_LABELS[self.settings.source]} | 게임패드 {pad}\n"
                f"속도 {fmt(data.speed if data else None)} km/h | 원본 {fmt(state.raw, 3)} | 라벨 {fmt(state.label)}\n"
                f"가속 {fmt(data.throttle if data else None)} | 브레이크 {fmt(data.brake if data else None)} "
                f"| HTTP 응답 간격 {fmt(state.reading.interval_ms, 1)} ms"
            )
            self.steer_meter.set(127 + (state.label or 0))
            self.packet_status.set(
                f"목적지 {self.settings.destination_ip}:{self.settings.destination_port} · "
                f"{self.settings.send_hz} Hz | 로컬 송신 {status.sent} · 오류 {status.errors} | D3-G ACK 없음"
            )
            elapsed = int(time.monotonic() - status.started) if active else 0
            self.start_time.set(f"{'수집 중' if active else '대기'} · {status.started_at or '—'} · {elapsed}초")
            self.message.set("\n".join(filter(None, (self.pad_problem, state.problem,
                                                        status.message, status.log_path))))
        pending = time.monotonic() < self.pending_until
        self.start_button.configure(state="normal" if valid and not active and not pending else "disabled")
        self.stop_button.configure(state="normal" if active else "disabled")
        self.apply_button.configure(state="disabled" if active or pending else "normal")
        self.root.after(25, self.refresh)

    def close(self):
        if not self.closing:
            self.closing = True
            if self.collector:
                self.collector.commands.put(("close", None))
        if self.collector and self.collector.is_alive():
            self.root.after(30, self.close)
        else:
            self.root.destroy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Validate the config and Tkinter without sending UDP")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        settings, error = read_settings(ROOT), ""
    except (ValueError, TypeError, OSError) as failure:
        logging.error("설정 파일 오류: %s", failure)
        if args.check:
            return 1
        settings, error = Settings(), f"설정 파일 오류: {failure}. 설정을 적용해 복구하세요."
    if args.check:
        print(f"Settings valid, Tk {tk.TkVersion}")
        return 0
    root = tk.Tk()
    Application(root, ROOT, settings, error)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
