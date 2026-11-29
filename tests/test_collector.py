import importlib.util
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

from steering_input import Calibration
from telemetry_client import Reading, parse_telemetry
from udp_sender import Collector, Settings, check_input, packet_for


def payload(speed=42.3, paused=False):
    return {
        "game": {"connected": True, "paused": paused},
        "truck": {"speed": speed, "gameSteer": -0.25, "userSteer": -1,
                  "gameThrottle": 0.2, "gameBrake": 0, "engineRpm": 1450.7, "gear": 6},
    }


def check(settings=Settings(), reading=None, pad=None):
    if reading is None:
        reading = Reading(parse_telemetry(payload()), 10.0, 50, 10.0, 16.0, True, "")
    return check_input(settings, settings.calibration(), reading, pad, 10.1)


class ContractTests(unittest.TestCase):
    def test_game_steer_and_units(self):
        state = check()
        packet = packet_for(state, 1, True, 123)
        self.assertEqual(packet, {
            "seq": 1, "timestamp_ms": 123, "collect_on": True,
            "joystick_x_raw": -0.25, "joystick_x": 31.75, "speed_kmh": 42.3,
            "throttle": 0.2, "brake": 0.0, "rpm": 1450, "gear": 6, "paused": False,
        })
        self.assertEqual(parse_telemetry(payload(-5)).speed, -5)
        self.assertEqual(check(Settings(source="userSteer")).label, 127)

    def test_calibration(self):
        cal = Calibration(-0.8, 0.2, 0.6)
        for raw, expected in [(-1, -127), (-0.3, -63.5), (0.2, 0), (0.4, 63.5), (1, 127)]:
            with self.subTest(raw=raw):
                self.assertEqual(cal.map(raw, 127), expected)

    def test_bad_config(self):
        for args in ({"destination_ip": "bad"}, {"destination_port": 65536}, {"send_hz": True},
                     {"telemetry_url": "http://example.com"}, {"center": 1}, {"label_scale": 128}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                Settings(**args)

    def test_bad_schema_and_out_of_range(self):
        for raw in (None, True, float("nan"), 1.01):
            data = payload()
            data["truck"]["gameSteer"] = raw
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_telemetry(data)

    def test_missing_steer_does_not_fall_back_to_zero(self):
        data = payload()
        del data["truck"]["gameSteer"]
        state = check(reading=Reading(parse_telemetry(data), 10.0, varied=True, changed_at=10.0))
        self.assertIsNone(state.label)
        self.assertTrue(state.problem)

    def test_unsafe_collection_states(self):
        reading = Reading(parse_telemetry(payload()), 10.0, varied=True, changed_at=10.0)
        for invalid in (replace(reading, received_at=9), replace(reading, changed_at=8),
                        replace(reading, varied=False), Reading(problem="offline"),
                        replace(reading, data=parse_telemetry(payload(paused=True))),
                        replace(reading, data=parse_telemetry({"game": {"connected": False, "paused": False}}))):
            with self.subTest(invalid=invalid):
                self.assertTrue(check(reading=invalid).problem)
        self.assertTrue(check(Settings(source="gamepad")).problem)
        self.assertTrue(check(Settings(source="gamepad"), pad=(0.4, 8.0)).problem)
        self.assertEqual(check(Settings(source="gamepad", invert=False), pad=(0.4, 10.0)).label, 50.8)

    def load_d3g(self, filename):
        source = Path(os.environ["TOPST_D3G_MODULES"]) / f"{filename}.py"
        spec = importlib.util.spec_from_file_location(f"d3g_{filename}", source)
        self.assertIsNotNone(spec)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        self.addCleanup(sys.modules.pop, spec.name)
        spec.loader.exec_module(module)
        return module

    @unittest.skipUnless(os.environ.get("TOPST_D3G_MODULES"), "Set TOPST_D3G_MODULES to run against the actual matcher")
    def test_original_d3g_sample_matcher(self):
        module = self.load_d3g("sample_matcher")
        matcher = module.SampleMatcher()
        for collect_on in (True, False):
            packet = packet_for(check(), 1, collect_on, 5000)
            packet["_recv_time_ms"] = 6000
            matcher.update_telemetry(json.loads(json.dumps(packet)))
            result = matcher.match_for_frame(6015)
            self.assertEqual(result.save, collect_on)
            if collect_on:
                row = matcher.make_label_row("000001", "frames_raw/000001.jpg", 6015, result.telemetry)
                self.assertEqual((row["label_x"], row["speed_kmh"], row["telemetry_ts_ms"]), (31.75, 42.3, 6000))

    @unittest.skipUnless(os.environ.get("TOPST_D3G_MODULES"), "Set TOPST_D3G_MODULES to run against the actual receiver")
    def test_original_d3g_udp_parser(self):
        module = self.load_d3g("pc1_telemetry_receiver")
        original_factory = socket.socket
        received = []

        class EndTest(Exception):
            pass

        class TestSocket(socket.socket):
            def bind(self, address):
                super().bind(address)
                with original_factory(socket.AF_INET, socket.SOCK_DGRAM) as tx:
                    tx.sendto(b"{bad", self.getsockname())
                    for on in (False, True):
                        packet = packet_for(check(), len(received), on, 123)
                        tx.sendto(json.dumps(packet).encode(), self.getsockname())

            def recvfrom(self, size):
                try:
                    return super().recvfrom(size)
                except TimeoutError as error:
                    raise AssertionError("D3-G did not receive the loopback test packets") from error

        module.socket = SimpleNamespace(
            socket=TestSocket, AF_INET=socket.AF_INET, SOCK_DGRAM=socket.SOCK_DGRAM,
            SOL_SOCKET=socket.SOL_SOCKET, SO_REUSEADDR=socket.SO_REUSEADDR, timeout=TimeoutError,
        )

        def callback(packet, _address):
            received.append(packet["collect_on"])
            if len(received) == 2:
                raise EndTest

        receiver = module.Pc1TelemetryReceiver("127.0.0.1", 0)
        with self.assertRaises(EndTest):
            receiver.listen(callback, save_collect_off=True)
        self.assertEqual(received, [False, True])
        self.assertEqual(receiver.stats.parse_errors, 1)


class MockFunbit(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.count += 1
        action = self.server.mode
        speed = 42 if action == "freeze" else 40 + self.server.count % 10
        raw = b"{broken" if action == "invalid" else json.dumps(payload(speed, action == "pause")).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *_args):
        pass


class LocalTransportTests(unittest.TestCase):
    def setUp(self):
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), MockFunbit)
        self.http.count, self.http.mode = 0, "drive"
        self.http_thread = threading.Thread(target=self.http.serve_forever, kwargs={"poll_interval": 0.03})
        self.http_thread.start()
        self.addCleanup(self.stop_http)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.addCleanup(self.sock.close)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(2.0)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        settings = Settings(destination_ip="127.0.0.1", destination_port=self.sock.getsockname()[1],
                            telemetry_url=f"http://127.0.0.1:{self.http.server_port}/api/ets2/telemetry",
                            unchanged_ms=250)
        self.collector = Collector(settings, self.directory)
        self.collector.start()
        self.addCleanup(self.close_collector)

    def stop_http(self):
        self.http.shutdown()
        self.http.server_close()
        self.http_thread.join(2)

    def close_collector(self):
        self.collector.commands.put(("close", None))
        self.collector.join(2)
        self.assertFalse(self.collector.is_alive())

    def recv(self):
        return json.loads(self.sock.recv(65535))

    def start_collection(self):
        deadline = time.monotonic() + 2
        while self.collector.preview().problem:
            if time.monotonic() >= deadline:
                self.fail(self.collector.preview().problem)
            time.sleep(0.01)
        self.collector.commands.put(("start", {"session_name": "mock"}))
        packet = self.recv()
        self.assertIs(packet["collect_on"], True)
        self.assertEqual(packet["joystick_x"], 31.75)

    def wait_for_stop(self):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            packet = self.recv()
            if packet["collect_on"] is False:
                return packet
        self.fail("No OFF packet")

    def test_start_stop_and_log(self):
        self.start_collection()
        self.collector.commands.put(("stop", None))
        off = self.wait_for_stop()
        self.assertGreater(off["seq"], 1)
        self.close_collector()
        lines = [json.loads(line) for line in next(self.directory.glob("*.jsonl")).read_text(encoding="utf-8").splitlines()]
        self.assertEqual(lines[0]["session_name"], "mock")
        self.assertIs(lines[-1]["collect_on"], False)
        self.assertIs(lines[-1]["udp_sent"], True)

    def test_pause(self):
        self.start_collection()
        self.http.mode = "pause"
        self.assertIs(self.wait_for_stop()["paused"], True)

    def test_frozen_responses(self):
        self.start_collection()
        self.http.mode = "freeze"
        self.wait_for_stop()

    def test_malformed_responses(self):
        self.start_collection()
        self.http.mode = "invalid"
        self.wait_for_stop()

    def test_server_disconnect(self):
        self.start_collection()
        self.stop_http()
        self.wait_for_stop()
