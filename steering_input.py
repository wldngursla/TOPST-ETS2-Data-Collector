"""Map a documented normalized steering input to the D3-G label scale."""

import os
from dataclasses import dataclass
from time import monotonic

from telemetry_client import number


@dataclass(frozen=True)
class Calibration:
    minimum: float = -1.0
    center: float = 0.0
    maximum: float = 1.0
    invert: bool = False

    def __post_init__(self):
        if not -1 <= self.minimum < self.center < self.maximum <= 1:
            raise ValueError("축 보정 범위는 -1 ≤ 최소 < 중립 < 최대 ≤ 1이어야 합니다")

    def map(self, raw, scale):
        raw = number(raw, "조향 입력", -1, 1)
        lower = self.center - self.minimum
        upper = self.maximum - self.center
        value = (raw - self.center) / (upper if raw >= self.center else lower)
        value = max(-1.0, min(1.0, value))
        return round(value * scale * (-1 if self.invert else 1), 6)


class Gamepads:
    def __init__(self):
        os.environ.setdefault("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1")
        os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
        import pygame

        self.pygame = pygame
        pygame.display.init()
        pygame.joystick.init()
        self.devices = {}
        self.refresh()

    def refresh(self):
        pygame = self.pygame
        pygame.event.pump()
        devices = {}
        for index in range(pygame.joystick.get_count()):
            device = pygame.joystick.Joystick(index)
            devices[device.get_instance_id()] = device
        self.devices = devices

    def poll(self, instance_id, axis):
        pygame = self.pygame
        events = pygame.event.get()
        if any(e.type in (pygame.JOYDEVICEADDED, pygame.JOYDEVICEREMOVED) for e in events):
            self.refresh()
        if instance_id not in self.devices:
            return None
        device = self.devices[instance_id]
        if not 0 <= axis < device.get_numaxes():
            return None
        return device.get_axis(axis), monotonic()
