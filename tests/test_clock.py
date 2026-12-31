from app.clock import daily_time, parse_clock
from tools.digest import digest_at
from tools.nudges import briefing_at, evening_at


def test_parse_clock_pads_and_rejects_impossible_times():
    assert parse_clock("7:30") == "07:30"
    assert parse_clock(" 23:59 ") == "23:59"
    assert parse_clock("25:00") is None
    assert parse_clock("12:60") is None
    assert parse_clock("noon") is None


def test_daily_time_prefers_stored_then_env_then_default(monkeypatch):
    monkeypatch.setenv("SOME_AT", "06:15")
    assert daily_time("07:00", "SOME_AT") == "07:00"
    assert daily_time(None, "SOME_AT") == "06:15"
    monkeypatch.setenv("SOME_AT", "25:00")
    assert daily_time(None, "SOME_AT") == "08:00"


def test_briefing_and_digest_times_follow_the_same_rule(monkeypatch):
    monkeypatch.setenv("CENTI_BRIEFING_AT", "25:00")
    monkeypatch.setenv("CENTI_DIGEST_AT", "7:5")
    monkeypatch.setenv("CENTI_EVENING_AT", "25:00")
    assert briefing_at() == "08:00"
    assert digest_at() == "08:00"
    assert evening_at() == "18:00"
