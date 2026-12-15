"""The activity counter.

Two things matter here and they pull in opposite directions: the counter must
*count* every kind of input, and it must be structurally incapable of recording
*what* was typed. The tests drive the callbacks directly (pynput's real
listeners need a live OS input stream, which a headless test does not have).
"""

from __future__ import annotations

from medrad_agent.activity import ActivityCounter, ActivitySnapshot


def test_snapshot_starts_empty():
    snap = ActivityCounter().snapshot()
    assert snap == ActivitySnapshot()
    assert snap.any_input is False


def test_key_presses_are_counted():
    c = ActivityCounter()
    for _ in range(5):
        c._on_press("a")  # the value is ignored on purpose
    assert c.snapshot().keys == 5


def test_clicks_count_the_press_not_the_release():
    c = ActivityCounter()
    c._on_click(0, 0, "left", True)   # press
    c._on_click(0, 0, "left", False)  # release — must not count
    assert c.snapshot().clicks == 1


def test_scrolls_are_counted():
    c = ActivityCounter()
    c._on_scroll(0, 0, 0, 1)
    c._on_scroll(0, 0, 0, -1)
    assert c.snapshot().scrolls == 2


def test_mouse_distance_accumulates():
    c = ActivityCounter()
    c._on_move(0, 0)     # establishes the origin, no distance yet
    c._on_move(3, 4)     # 5px
    c._on_move(3, 4)     # no movement
    c._on_move(6, 8)     # +5px
    assert c.snapshot().mouse_px == 10


def test_snapshot_resets_counts_but_not_position():
    c = ActivityCounter()
    c._on_press("x")
    c._on_move(0, 0)
    c._on_move(10, 0)
    first = c.snapshot()
    assert first.keys == 1
    assert first.mouse_px == 10

    # A second snapshot with no new input is empty — counts reset.
    assert c.snapshot() == ActivitySnapshot()

    # Position carried over, so distance is measured from (10, 0), not re-zeroed.
    c._on_move(13, 4)  # 5px from (10, 0)
    assert c.snapshot().mouse_px == 5


def test_any_input_reflects_every_channel():
    assert ActivitySnapshot(keys=1).any_input is True
    assert ActivitySnapshot(clicks=1).any_input is True
    assert ActivitySnapshot(scrolls=1).any_input is True
    assert ActivitySnapshot(mouse_px=1).any_input is True
    assert ActivitySnapshot().any_input is False


def test_counter_exposes_only_counts_never_content():
    """The structural privacy guarantee: a snapshot is four integers. There is
    no field, attribute, or buffer on it that could hold a key, a character, or
    a sequence — so keystroke content cannot leak through this surface even by
    accident."""
    c = ActivityCounter()
    c._on_press("s")
    c._on_press("e")
    c._on_press("c")
    c._on_press("r")
    c._on_press("e")
    c._on_press("t")
    snap = c.snapshot()

    assert snap.keys == 6
    # Every public value on the snapshot is an int; none is text.
    values = [getattr(snap, f) for f in ("keys", "clicks", "scrolls", "mouse_px")]
    assert all(isinstance(v, int) for v in values)
    assert not any(isinstance(v, str) for v in vars(snap).values())
