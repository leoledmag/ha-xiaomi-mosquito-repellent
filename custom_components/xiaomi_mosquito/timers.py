"""Schedules stored in the repellent (Mi Home plugin "定时").

Taken from the Mi Home plugin of ``zimi.mosq.v1`` (plugin 1000054, version
155). The device keeps 11 slots in the Zimi service (0xFE01):

* slots 0-9: schedules created in the app (turn on at *start*, off at *end*)
* slot 10: the "button schedule" (a 10 hour daily cycle set from the app)

Characteristics:

* ``0x0006`` (read/notify): 11 bytes, one per slot: ``0xFF`` = empty, else
  the slot's *enable* value (1 = active, 0 = paused)
* ``0x0003`` (write): select a slot (1 byte)
* ``0x0004`` (read/write): content of the selected slot, 6 bytes
  ``[enable, repeat, start_h, start_m, end_h, end_m]``. ``enable = 0xFF``
  deletes the slot. ``repeat`` is a day mask (Sun = 1, Mon = 2 ... Sat = 64)
  or ``0xFF`` for "once". Times are **UTC**.
* ``0x0005`` (write): device clock, Unix time 4 bytes little endian.

The Mi Home plugin converts local hours to UTC without moving the days when
the conversion crosses midnight; here the day mask is rotated as well so the
schedule runs on the days the user chose.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import time

TIMER_SLOTS = 11
APP_SLOTS = 10
BUTTON_SLOT = 10
EMPTY = 0xFF
REPEAT_ONCE = 0xFF

# Python weekday (Mon = 0) -> plugin bit (Sun = 1, Mon = 2 ... Sat = 64)
DAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def day_bit(weekday: int) -> int:
    """Bit of a Python weekday (Monday = 0) in the device mask."""
    return 1 << ((weekday + 1) % 7)


def days_to_mask(days: list[str] | set[str] | tuple[str, ...]) -> int:
    """Day names (mon..sun) -> device mask; empty means 'once'."""
    mask = 0
    for day in days:
        mask |= day_bit(DAY_NAMES.index(day))
    return mask or REPEAT_ONCE


def mask_to_days(mask: int) -> list[str]:
    """Device mask -> day names (empty for 'once')."""
    if mask in (REPEAT_ONCE, 0):
        return []
    return [name for wd, name in enumerate(DAY_NAMES) if mask & day_bit(wd)]


def _rotate(mask: int, shift: int) -> int:
    """Move every day of the mask ``shift`` days forward (Sun..Sat ring)."""
    if mask in (REPEAT_ONCE, 0) or shift % 7 == 0:
        return mask
    out = 0
    for bit in range(7):
        if mask & (1 << bit):
            out |= 1 << ((bit + shift) % 7)
    return out


def _shift(minutes: int, offset: int) -> tuple[int, int]:
    """Apply an offset (minutes) to a time of day: (new minutes, day change)."""
    total = minutes + offset
    return total % 1440, total // 1440


@dataclass
class DeviceTimer:
    """Raw content of one slot as stored in the device (UTC)."""

    slot: int
    enable: int = EMPTY
    repeat: int = REPEAT_ONCE
    start_h: int = 0
    start_m: int = 0
    end_h: int = 0
    end_m: int = 0

    @property
    def empty(self) -> bool:
        """True when the slot is free."""
        return self.enable == EMPTY

    def to_bytes(self) -> bytes:
        """Payload for characteristic 0x0004."""
        return bytes([self.enable, self.repeat, self.start_h, self.start_m, self.end_h, self.end_m])

    @classmethod
    def from_bytes(cls, slot: int, raw: bytes) -> DeviceTimer:
        """Parse characteristic 0x0004."""
        raw = bytes(raw) + bytes(6)
        return cls(slot, raw[0], raw[1], raw[2] % 24, raw[3] % 60, raw[4] % 24, raw[5] % 60)


@dataclass
class Schedule:
    """A schedule in local time, as shown in Home Assistant."""

    slot: int
    enabled: bool
    start: time
    end: time
    days: list[str] = field(default_factory=list)  # empty = once

    def as_dict(self) -> dict:
        """Serializable form (service responses, attributes)."""
        return {
            "slot": self.slot,
            "button_schedule": self.slot == BUTTON_SLOT,
            "enabled": self.enabled,
            "start": self.start.strftime("%H:%M"),
            "end": self.end.strftime("%H:%M"),
            "days": list(self.days),
            "repeat": "weekly" if self.days else "once",
        }


def to_device(schedule: Schedule, utc_offset_minutes: int) -> DeviceTimer:
    """Local schedule -> device slot (UTC)."""
    start, day_change = _shift(
        schedule.start.hour * 60 + schedule.start.minute, -utc_offset_minutes
    )
    end, _ = _shift(schedule.end.hour * 60 + schedule.end.minute, -utc_offset_minutes)
    repeat = _rotate(days_to_mask(schedule.days), day_change)
    return DeviceTimer(
        schedule.slot,
        1 if schedule.enabled else 0,
        repeat,
        start // 60,
        start % 60,
        end // 60,
        end % 60,
    )


def reoffset(timer: DeviceTimer, old_offset: int, new_offset: int) -> DeviceTimer:
    """Same local times for a new UTC offset (daylight saving change)."""
    schedule = from_device(timer, old_offset)
    if schedule is None:
        return timer
    moved = to_device(schedule, new_offset)
    moved.enable = timer.enable  # keep the raw value (1 active, 0 paused)
    return moved


def from_device(timer: DeviceTimer, utc_offset_minutes: int) -> Schedule | None:
    """Device slot (UTC) -> local schedule (None when empty)."""
    if timer.empty:
        return None
    start, day_change = _shift(timer.start_h * 60 + timer.start_m, utc_offset_minutes)
    end, _ = _shift(timer.end_h * 60 + timer.end_m, utc_offset_minutes)
    repeat = _rotate(timer.repeat, day_change)
    return Schedule(
        slot=timer.slot,
        enabled=timer.enable == 1,
        start=time(start // 60, start % 60),
        end=time(end // 60, end % 60),
        days=mask_to_days(repeat),
    )
