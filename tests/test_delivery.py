from datetime import timedelta

from app.delivery import Due, Message, deliver, delivered
from tests.conftest import at


def counting(text: str):
    calls = []

    def compose():
        calls.append(text)
        return Message(text)

    return compose, calls


def test_a_nudge_is_sent_once_across_ticks(sender):
    compose, calls = counting("hello")
    job = lambda now: [Due(key="k", compose=compose)]

    for minute in range(3):
        deliver([job], at(12, 8, minute), sender)

    assert sender.texts == ["hello"]
    assert calls == ["hello"]
    assert delivered("k")


def test_a_failed_send_retries_the_stored_message_after_backoff(sender):
    compose, calls = counting("digest")
    job = lambda now: [Due(key="k", compose=compose)]
    sender.failures = 2

    deliver([job], at(12, 8, 0), sender)
    deliver([job], at(12, 8, 0) + timedelta(seconds=20), sender)
    assert sender.texts == []

    deliver([job], at(12, 8, 1), sender)
    assert sender.texts == []

    deliver([job], at(12, 8, 5), sender)
    assert sender.texts == []

    deliver([job], at(12, 8, 6), sender)
    assert sender.texts == ["digest"]
    assert calls == ["digest"]


def test_a_failed_compose_backs_off_before_composing_again(sender):
    attempts = []

    def compose():
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("calendar down")
        return Message("ok")

    job = lambda now: [Due(key="k", compose=compose)]
    deliver([job], at(12, 8, 0), sender)
    deliver([job], at(12, 8, 0) + timedelta(seconds=20), sender)
    assert len(attempts) == 1

    deliver([job], at(12, 8, 1), sender)
    assert sender.texts == ["ok"]


def test_an_expired_nudge_is_dropped(sender):
    sender.failures = 1
    job = lambda now: [Due(key="prep", compose=lambda: Message("soon"), expires_at=at(12, 9))]

    deliver([job], at(12, 8, 50), sender)
    deliver([job], at(12, 9, 0), sender)

    assert sender.texts == []
    assert not delivered("prep")


def test_a_waiting_nudge_the_job_stopped_asking_for_expires(sender):
    sender.failures = 1
    yesterday = lambda now: [Due(key="briefing:11", compose=lambda: Message("old"), expires_at=at(12, 0))]
    deliver([yesterday], at(11, 23, 59), sender)

    deliver([lambda now: []], at(12, 0, 1), sender)
    deliver([yesterday], at(12, 0, 2), sender)

    assert sender.texts == []


def test_a_skipped_nudge_is_not_composed_again(sender):
    calls = []

    def compose():
        calls.append(1)
        return None

    job = lambda now: [Due(key="k", compose=compose)]
    deliver([job], at(12, 8, 0), sender)
    deliver([job], at(12, 8, 1), sender)

    assert calls == [1]
    assert sender.texts == []


def test_one_failing_job_does_not_block_the_others(sender):
    def broken(now):
        raise RuntimeError("boom")

    def bad_compose():
        raise RuntimeError("bad")

    jobs = [
        broken,
        lambda now: [Due(key="a", compose=bad_compose), Due(key="b", compose=lambda: Message("b"))],
        lambda now: [Due(key="c", compose=lambda: Message("c"))],
    ]
    deliver(jobs, at(12, 8), sender)

    assert sender.texts == ["b", "c"]


def test_on_sent_runs_once_after_sending(sender):
    marks = []
    job = lambda now: [Due(key="k", compose=lambda: Message("x"), on_sent=lambda: marks.append(1))]
    sender.failures = 1

    deliver([job], at(12, 8, 0), sender)
    assert marks == []
    deliver([job], at(12, 8, 2), sender)
    deliver([job], at(12, 8, 3), sender)

    assert marks == [1]
