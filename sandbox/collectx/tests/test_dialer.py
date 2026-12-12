from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from collectx import dialer

IST = ZoneInfo("Asia/Kolkata")
CFG = {"timezone": "Asia/Kolkata", "start": "08:00", "end": "19:00", "block_sundays": False}


@pytest.mark.parametrize("hh,mm,allowed", [(7, 59, False), (8, 0, True), (13, 0, True), (18, 59, True),
                                            (19, 0, False), (21, 30, False)])
def test_calling_window(hh, mm, allowed):
    ok, reason = dialer.can_call(datetime(2026, 12, 10, hh, mm, tzinfo=IST), CFG)
    assert ok is allowed
    if not allowed:
        assert reason == "CALL_WINDOW_CLOSED"


def test_window_is_evaluated_in_ist_even_for_utc_input():
    # 13:00 UTC = 18:30 IST -> allowed; 13:31 UTC = 19:01 IST -> blocked
    assert dialer.can_call(datetime(2026, 12, 10, 13, 0, tzinfo=timezone.utc), CFG)[0] is True
    assert dialer.can_call(datetime(2026, 12, 10, 13, 31, tzinfo=timezone.utc), CFG)[0] is False


def test_live_config_matches_compliance_rule():
    cfg = dialer.load_config("calling_hours.yaml")
    assert (cfg["start"], cfg["end"], cfg["timezone"]) == ("08:00", "19:00", "Asia/Kolkata")
