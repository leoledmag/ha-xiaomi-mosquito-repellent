"""Schedules stored in the device (Mi Home plugin protocol)."""

from datetime import time

import pytest

from wx08zm.ble import read_timers, sync_clock, write_timer
from wx08zm.const import (
    CHAR_ZIMI_CLOCK,
    CHAR_ZIMI_TIMER,
    CHAR_ZIMI_TIMER_ID,
    CHAR_ZIMI_TIMER_INDEX,
)
from wx08zm.timers import (
    REPEAT_ONCE,
    DeviceTimer,
    Schedule,
    days_to_mask,
    from_device,
    mask_to_days,
    reoffset,
    to_device,
)


def test_day_mask():
    assert days_to_mask(["sun"]) == 1
    assert days_to_mask(["mon", "tue", "wed", "thu", "fri"]) == 0b0111110
    assert days_to_mask([]) == REPEAT_ONCE
    assert mask_to_days(0b1000001) == ["sat", "sun"]
    assert mask_to_days(REPEAT_ONCE) == []


def test_local_to_utc_like_the_plugin():
    # Madrid in winter (UTC+1): 21:00-07:00 every day -> 20:00-06:00 UTC
    sched = Schedule(
        0, True, time(21, 0), time(7, 0), ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    )
    timer = to_device(sched, 60)
    assert timer.to_bytes() == bytes([1, 0x7F, 20, 0, 6, 0])
    assert from_device(timer, 60) == sched


def test_days_move_when_utc_crosses_midnight():
    # 00:30 on Monday in UTC+2 is Sunday 22:30 UTC
    sched = Schedule(3, False, time(0, 30), time(6, 0), ["mon"])
    timer = to_device(sched, 120)
    assert (timer.enable, timer.start_h, timer.start_m) == (0, 22, 30)
    assert mask_to_days(timer.repeat) == ["sun"]
    assert from_device(timer, 120) == sched


def test_empty_slot():
    assert from_device(DeviceTimer(4), 60) is None
    assert DeviceTimer(4).to_bytes() == bytes([0xFF, 0xFF, 0, 0, 0, 0])


class FakeTimers:
    """Characteristics 0x0003-0x0006 without a service table."""

    def __init__(self):
        self.slots = {1: bytes([1, 0x7F, 20, 0, 6, 0]), 10: bytes([1, 0x7F, 8, 15, 18, 15])}
        self.selected = None
        self.writes = []

    async def read_gatt_char(self, char):
        if char == CHAR_ZIMI_TIMER_INDEX:
            return bytearray(self.slots.get(i, b"\xff")[0] for i in range(11))
        if char == CHAR_ZIMI_TIMER:
            return bytearray(self.slots[self.selected])
        raise AssertionError(char)

    async def write_gatt_char(self, char, data, response=None):
        self.writes.append((char, bytes(data)))
        if char == CHAR_ZIMI_TIMER_ID:
            self.selected = data[0]
        elif char == CHAR_ZIMI_TIMER:
            if data[0] == 0xFF:
                self.slots.pop(self.selected, None)
            else:
                self.slots[self.selected] = bytes(data)


@pytest.mark.asyncio
async def test_read_write_delete():
    dev = FakeTimers()
    timers = await read_timers(dev)
    assert len(timers) == 11
    assert [t.slot for t in timers if not t.empty] == [1, 10]
    assert timers[10].start_m == 15

    await write_timer(dev, to_device(Schedule(2, True, time(22, 0), time(23, 0), []), 60))
    assert dev.slots[2] == bytes([1, 0xFF, 21, 0, 22, 0])
    await write_timer(dev, DeviceTimer(1))
    assert 1 not in dev.slots

    await sync_clock(dev, 0x12345678)
    assert dev.writes[-1] == (CHAR_ZIMI_CLOCK, bytes.fromhex("78563412"))


def test_reoffset_keeps_local_time():
    # 21:00-07:00 Mon-Fri saved in winter (UTC+1), summer is UTC+2
    winter = to_device(
        Schedule(0, False, time(21, 0), time(7, 0), ["mon", "tue", "wed", "thu", "fri"]), 60
    )
    summer = reoffset(winter, 60, 120)
    assert (summer.start_h, summer.end_h, summer.enable) == (19, 5, 0)
    assert from_device(summer, 120) == from_device(winter, 60)
    assert reoffset(DeviceTimer(5), 60, 120).empty
