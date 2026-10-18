"""sessions.py skip-rule matrix (unit 02, step 3).

Guards the unit's completion criteria 5 (skip rule matrix — each row a raw
event stream) and 6 (stop semantics: content cleared / ``off`` -> no skip)
against the normative semantics (unit-02 Scope "The semantics", intent
D3/D4). Boundary rows pin the strict comparisons (``pos / dur < 0.5``,
``pos < 30``); the data-shape rows pin step 2's recorded contract
(ASSUMPTIONS 5: non-numeric / non-positive position data is absent;
ASSUMPTIONS 7: a break state ends the session without a skip even when
the same event carries a content change). States are raw dicts via
tests.ha_ws_mock.make_state — the shape invariant 21 delivers.
"""

import pytest

from app.telemetry import SessionTracker
from tests.ha_ws_mock import make_state

ENTITY = "media_player.tv"
TRACK_A = "spotify://track/abc123"
TRACK_B = "spotify://track/def456"
# Both parse as two-segment MA-shaped URIs with media_type != "track"
# (intent D2) — unresolvable, the radio-stream shape.
RADIO = "http://radio.example.com/live"
RADIO_2 = "http://radio2.example.com/live"


def _st(uri: str | None = None, name: str = "playing", **attributes: object) -> dict:
    """A raw state dict; ``uri=None`` omits ``media_content_id`` unless
    the caller passes one explicitly."""
    if uri is not None:
        attributes = {
            "media_content_id": uri,
            "media_content_type": "music",
            "media_title": "Song",
            **attributes,
        }
    return make_state(ENTITY, name, **attributes)


def _a(name: str = "playing", **attributes: object) -> dict:
    return _st(TRACK_A, name, **attributes)


def _b(name: str = "playing", **attributes: object) -> dict:
    return _st(TRACK_B, name, **attributes)


def _seed(state: dict) -> tuple:
    return ("seed", state)


def _feed(old: dict | None, new: dict) -> tuple:
    return ("feed", old, new)


def _run(events: list[tuple]) -> list[tuple[str, str]]:
    """Replay a raw event stream on a fresh tracker; return (kind, item_id)."""
    tracker = SessionTracker()
    transitions = []
    for event in events:
        if event[0] == "seed":
            transitions.extend(tracker.seed(ENTITY, event[1]))
        else:
            transitions.extend(tracker.feed(ENTITY, event[1], event[2]))
    return [(t.kind, t.item_id) for t in transitions]


SEED_A = _seed(_a(media_position=0, media_duration=200))
NEW_B = _b(media_position=0, media_duration=210)

PLAY_A = ("play", "abc123")
SKIP_A = ("skip", "abc123")
PLAY_B = ("play", "def456")

# (events, expected (kind, item_id) sequence) — one row per matrix entry.
# Every expected sequence includes the seed's own play (SEED_A is an active
# resolvable state), so the rows pin the whole stream, not just the
# interrupting event.
MATRIX = [
    # --- criterion 5: the skip rule, per the normative semantics ----------
    pytest.param(
        [SEED_A, _feed(_a(media_position=10, media_duration=200), NEW_B)],
        [PLAY_A, SKIP_A, PLAY_B],
        id="early-exit-under-50pct-skip-plus-play",
    ),
    pytest.param(
        [SEED_A, _feed(_a(media_position=150, media_duration=200), NEW_B)],
        [PLAY_A, PLAY_B],
        id="late-exit-over-50pct-play-only",
    ),
    pytest.param(
        [SEED_A, _feed(_a(media_position=20), NEW_B)],
        [PLAY_A, SKIP_A, PLAY_B],
        id="no-duration-pos-under-30-skip",
    ),
    pytest.param(
        [SEED_A, _feed(_a(media_position=60), NEW_B)],
        [PLAY_A, PLAY_B],
        id="no-duration-pos-over-30-no-skip",
    ),
    pytest.param(
        [SEED_A, _feed(_a(media_duration=200), NEW_B)],
        [PLAY_A, PLAY_B],
        id="no-position-no-skip",
    ),
    pytest.param(
        [SEED_A, _feed(_a(media_position=10, media_duration=200), _st(RADIO))],
        [PLAY_A, SKIP_A],
        id="early-exit-to-unresolvable-radio-skip-only",
    ),
    pytest.param(
        [
            SEED_A,
            _feed(
                _a(media_position=5, media_duration=200),
                _a(name="paused", media_position=10, media_duration=200),
            ),
            _feed(_a(name="paused", media_position=10, media_duration=200), NEW_B),
        ],
        [PLAY_A, SKIP_A, PLAY_B],
        id="exit-after-pause-early-skip",
    ),
    # --- criterion 5: boundary pins (the comparisons are strict) ----------
    pytest.param(
        [SEED_A, _feed(_a(media_position=100, media_duration=200), NEW_B)],
        [PLAY_A, PLAY_B],
        id="exactly-50pct-no-skip",
    ),
    pytest.param(
        [SEED_A, _feed(_a(media_position=99, media_duration=200), NEW_B)],
        [PLAY_A, SKIP_A, PLAY_B],
        id="just-under-50pct-skip",
    ),
    pytest.param(
        [SEED_A, _feed(_a(media_position=0, media_duration=200), NEW_B)],
        [PLAY_A, SKIP_A, PLAY_B],
        id="zero-position-skip",
    ),
    pytest.param(
        [SEED_A, _feed(_a(media_position=30), NEW_B)],
        [PLAY_A, PLAY_B],
        id="no-duration-pos-exactly-30-no-skip",
    ),
    pytest.param(
        [SEED_A, _feed(_a(media_position=29), NEW_B)],
        [PLAY_A, SKIP_A, PLAY_B],
        id="no-duration-pos-just-under-30-skip",
    ),
    # --- criterion 5: missing / malformed position data (step 2 ASSUMPTIONS 5)
    pytest.param(
        [SEED_A, _feed(_a(), NEW_B)],
        [PLAY_A, PLAY_B],
        id="no-position-no-duration-no-skip",
    ),
    pytest.param(
        [SEED_A, _feed(_a(media_position="10", media_duration=200), NEW_B)],
        [PLAY_A, PLAY_B],
        id="non-numeric-position-taken-as-absent-no-skip",
    ),
    pytest.param(
        [SEED_A, _feed(_a(media_position=20, media_duration="200"), NEW_B)],
        [PLAY_A, SKIP_A, PLAY_B],
        id="non-numeric-duration-falls-back-to-30s-skip",
    ),
    pytest.param(
        [SEED_A, _feed(_a(media_position=10, media_duration=0), NEW_B)],
        [PLAY_A, SKIP_A, PLAY_B],
        id="zero-duration-falls-back-under-30-skip",
    ),
    pytest.param(
        [SEED_A, _feed(_a(media_position=45, media_duration=0), NEW_B)],
        [PLAY_A, PLAY_B],
        id="zero-duration-falls-back-over-30-no-skip",
    ),
    # --- criterion 5: "only if its play was counted" -----------------------
    pytest.param(
        [
            _seed(_a(name="paused", media_position=10, media_duration=200)),
            _feed(_a(name="paused", media_position=10, media_duration=200), NEW_B),
        ],
        [PLAY_B],
        id="play-never-counted-no-skip",
    ),
    pytest.param(
        [
            _seed(_st(RADIO)),
            _feed(_st(RADIO, media_position=10, media_duration=200), NEW_B),
        ],
        [PLAY_B],
        id="unresolvable-session-never-skips",
    ),
    pytest.param(
        [
            _seed(_a(media_position=0, media_duration=200, media_title="")),
            _feed(_a(media_position=10, media_duration=200, media_title=""), NEW_B),
        ],
        [PLAY_A, SKIP_A, PLAY_B],
        id="no-title-play-still-counted-early-exit-skip",
    ),
    # --- criterion 5: the skip decision is independent of the new state ----
    pytest.param(
        [
            SEED_A,
            _feed(_a(media_position=10, media_duration=200), _b(name="paused", media_duration=210)),
            _feed(_b(name="paused", media_duration=210), NEW_B),
        ],
        [PLAY_A, SKIP_A, PLAY_B],
        id="change-to-paused-new-content-skip-only-then-play",
    ),
    pytest.param(
        [
            _feed(None, _st(RADIO)),
            _feed(_st(RADIO, media_position=10, media_duration=200), _st(RADIO_2)),
        ],
        [],
        id="unresolvable-to-unresolvable-no-transition",
    ),
    pytest.param(
        [
            SEED_A,
            _feed(_a(media_position=10, media_duration=200), NEW_B),
            _feed(NEW_B, _b(media_position=5, media_duration=210)),
        ],
        [PLAY_A, SKIP_A, PLAY_B],
        id="skip-at-most-one-per-session",
    ),
    # --- criterion 6: stop semantics (stop is not a skip) -------------------
    pytest.param(
        [SEED_A, _feed(_a(media_position=10, media_duration=200), _st(None))],
        [PLAY_A],
        id="stop-content-cleared-no-skip",
    ),
    pytest.param(
        [SEED_A, _feed(_a(media_position=10, media_duration=200), _st(None, media_content_id=""))],
        [PLAY_A],
        id="stop-content-cleared-empty-string-no-skip",
    ),
    pytest.param(
        [SEED_A, _feed(_a(media_position=10, media_duration=200), _st(None, name="off"))],
        [PLAY_A],
        id="stop-to-off-no-skip",
    ),
    pytest.param(
        [SEED_A, _feed(_a(media_position=10, media_duration=200), _st(None, name="idle"))],
        [PLAY_A],
        id="stop-to-idle-no-skip",
    ),
    pytest.param(
        [SEED_A, _feed(_a(media_position=10, media_duration=200), _st(TRACK_B, name="off"))],
        [PLAY_A],
        id="stop-to-off-with-content-change-no-skip",
    ),
]


@pytest.mark.parametrize("events,expected", MATRIX)
def test_skip_rule_matrix(events: list[tuple], expected: list[tuple[str, str]]) -> None:
    """Each row is a raw event stream; the full expected (kind, item_id)
    sequence pins the skip rule (criterion 5) and stop semantics
    (criterion 6) exactly — no more, no fewer transitions."""
    assert _run(events) == expected
