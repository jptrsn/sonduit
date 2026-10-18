"""sessions.py core tests (unit 02, step 2).

Guards the unit's completion criteria 3, 4, 7, 8, 9 against the
normative semantics (unit-02 Scope "The semantics", intent D3/D4):
seeding, dedup across attribute ticks, session lifecycle (idle/off gap,
repeat-one, unavailable), feed ordering [skip(old), play(new)], and
reset(). The exhaustive skip-rule matrix and stop semantics are step 3
(tests/test_sessions_skip.py). States are raw dicts via
tests.ha_ws_mock.make_state — the shape invariant 21 delivers.
"""

import pytest

from app.telemetry import SessionTracker, Transition
from tests.ha_ws_mock import make_state

ENTITY = "media_player.tv"
TRACK_A = "spotify://track/abc123"
TRACK_B = "spotify://track/def456"
# Parses as a two-segment MA URI but media_type != "track" (intent D2).
RADIO_URI = "http://radio.example.com/live"

FULL_FIELDS = {
    "title": "Song",
    "artist": "Artist Name",
    "album": "Album Name",
    "duration": 200,
    "artwork_url": "https://example.com/cover.jpg",
}


def _state(
    uri: str,
    state_name: str = "playing",
    title: str = "Song",
    *,
    entity: str = ENTITY,
    **extra: object,
) -> dict:
    attributes = {
        "media_content_id": uri,
        "media_content_type": "music",
        "media_title": title,
        "media_artist": "Artist Name",
        "media_album_name": "Album Name",
        "media_duration": 200,
        "media_position": 0,
        "entity_picture": "https://example.com/cover.jpg",
        **extra,
    }
    return make_state(entity, state_name, **attributes)


def _kinds(transitions: list[Transition]) -> list[str]:
    return [t.kind for t in transitions]


def _play(item_id: str, title: str = "Song") -> Transition:
    return Transition(
        kind="play",
        provider="spotify",
        item_id=item_id,
        fields={**FULL_FIELDS, "title": title},
    )


# --- criterion 3: seeding ---------------------------------------------------


def test_seed_active_resolvable_emits_exactly_one_play() -> None:
    transitions = SessionTracker().seed(ENTITY, _state(TRACK_A))
    assert transitions == [_play("abc123")]


def test_seed_buffering_counts_as_active() -> None:
    assert _kinds(SessionTracker().seed(ENTITY, _state(TRACK_A, "buffering"))) == ["play"]


def test_seed_paused_emits_nothing() -> None:
    assert SessionTracker().seed(ENTITY, _state(TRACK_A, "paused")) == []


@pytest.mark.parametrize(
    "attributes",
    [
        pytest.param({"media_content_id": "party"}, id="no-scheme-dashboard"),
        pytest.param({"media_content_id": "now_playing/p1"}, id="dashboard-entity"),
        pytest.param({"media_content_id": RADIO_URI}, id="non-track-uri"),
        pytest.param({"media_content_id": "tidal://album/999"}, id="album-not-track"),
        pytest.param({}, id="no-content"),
    ],
)
def test_seed_unresolvable_emits_nothing(attributes: dict) -> None:
    assert SessionTracker().seed(ENTITY, make_state(ENTITY, "playing", **attributes)) == []


def test_double_seed_same_entity_content_emits_still_one_play() -> None:
    tracker = SessionTracker()
    first = tracker.seed(ENTITY, _state(TRACK_A))
    second = tracker.seed(ENTITY, _state(TRACK_A, "playing", media_position=10))
    assert _kinds(first) == ["play"]
    assert second == []


def test_seed_resolvable_track_without_title_still_counts_play() -> None:
    # ASSUMPTION 8 (review r1 finding 1): a track whose state lacks a usable
    # media_title still emits a counted play (fields=None); dropping no-title
    # plays is the pipeline's D5 job (unit 03), not the tracker's — and the
    # counted play makes a later early exit skip-eligible.
    transitions = SessionTracker().seed(ENTITY, _state(TRACK_A, title=""))
    assert [(t.kind, t.fields) for t in transitions] == [("play", None)]


def test_sessions_are_isolated_per_entity() -> None:
    # The tracker is per-player (unit-02 Scope): sessions are keyed by
    # entity_id, so one entity's transitions never touch another's session.
    other = "media_player.living_room"
    tracker = SessionTracker()
    assert _kinds(tracker.seed(ENTITY, _state(TRACK_A))) == ["play"]
    assert _kinds(tracker.seed(other, _state(TRACK_A, entity=other))) == ["play"]
    old = _state(TRACK_A, "playing", media_position=10, media_duration=200, entity=other)
    new = _state(TRACK_B, "playing", title="Next", entity=other)
    assert _kinds(tracker.feed(other, old, new)) == ["skip", "play"]
    # ENTITY's session is untouched: the same content still ticks silently.
    assert (
        tracker.feed(ENTITY, _state(TRACK_A), _state(TRACK_A, "playing", media_position=30)) == []
    )


def test_seed_unresolvable_then_content_change_emits_no_skip() -> None:
    tracker = SessionTracker()
    radio = make_state(ENTITY, "playing", media_content_id=RADIO_URI)
    assert tracker.seed(ENTITY, radio) == []
    transitions = tracker.feed(ENTITY, radio, _state(TRACK_B, title="Next"))
    assert _kinds(transitions) == ["play"]


# --- criterion 4: dedup (N >= 10 ticks) -------------------------------------


def test_dedup_attribute_ticks_emit_exactly_one_play() -> None:
    tracker = SessionTracker()
    # N >= 10 state changes for the same active content: media_position
    # ticks, play -> buffering -> play, a volume change, pause -> resume.
    steps = [
        ("playing", 0),
        ("playing", 5),
        ("buffering", 10),
        ("playing", 15),
        ("playing", 20),
        ("playing", 20),  # same position, other attribute churn
        ("paused", 20),
        ("playing", 21),
        ("buffering", 35),
        ("playing", 40),
        ("playing", 45),
        ("playing", 50),
    ]
    assert len(steps) >= 10
    transitions: list[Transition] = []
    previous: dict | None = None
    for index, (state_name, position) in enumerate(steps):
        extra = {"volume_level": 0.4} if index == 4 else {}
        new_state = _state(TRACK_A, state_name, media_position=position, **extra)
        transitions.extend(tracker.feed(ENTITY, previous, new_state))
        previous = new_state
    assert _kinds(transitions) == ["play"]


# --- criterion 7: session lifecycle ------------------------------------------


@pytest.mark.parametrize("gap", ["idle", "off"])
def test_same_uri_after_gap_counts_fresh_play(gap: str) -> None:
    tracker = SessionTracker()
    assert _kinds(tracker.seed(ENTITY, _state(TRACK_A))) == ["play"]
    mid = _state(TRACK_A, "playing", media_position=50)
    assert tracker.feed(ENTITY, mid, _state(TRACK_A, gap)) == []
    again = tracker.feed(ENTITY, _state(TRACK_A, gap), _state(TRACK_A))
    assert _kinds(again) == ["play"]


def test_same_uri_refired_without_gap_emits_nothing() -> None:
    tracker = SessionTracker()
    tracker.seed(ENTITY, _state(TRACK_A))
    # repeat-one reload / state re-fire (intent D4): same content_id.
    assert (
        tracker.feed(
            ENTITY,
            _state(TRACK_A, "playing", media_position=0),
            _state(TRACK_A, "playing", media_position=0),
        )
        == []
    )


def test_unavailable_mid_session_ends_session_without_transition() -> None:
    tracker = SessionTracker()
    tracker.seed(ENTITY, _state(TRACK_A))
    unavailable = make_state(ENTITY, "unavailable")
    assert tracker.feed(ENTITY, _state(TRACK_A, "playing", media_position=30), unavailable) == []
    resumed = tracker.feed(ENTITY, unavailable, _state(TRACK_A))
    assert _kinds(resumed) == ["play"]


# --- criterion 8: feed ordering -----------------------------------------------


def test_single_interrupting_event_yields_skip_then_play() -> None:
    tracker = SessionTracker()
    assert _kinds(tracker.seed(ENTITY, _state(TRACK_A))) == ["play"]
    old = _state(TRACK_A, "playing", media_position=10, media_duration=200)
    new = _state(TRACK_B, "playing", title="Next", media_position=0)
    transitions = tracker.feed(ENTITY, old, new)
    assert _kinds(transitions) == ["skip", "play"]
    skip, play = transitions
    assert (skip.provider, skip.item_id, skip.fields) == ("spotify", "abc123", None)
    assert (play.provider, play.item_id) == ("spotify", "def456")
    assert play.fields == {**FULL_FIELDS, "title": "Next"}


def test_exit_to_unresolvable_radio_is_skip_without_play() -> None:
    tracker = SessionTracker()
    tracker.seed(ENTITY, _state(TRACK_A))
    old = _state(TRACK_A, "playing", media_position=10, media_duration=200)
    radio = make_state(ENTITY, "playing", media_content_id=RADIO_URI)
    transitions = tracker.feed(ENTITY, old, radio)
    assert [(t.kind, t.item_id) for t in transitions] == [("skip", "abc123")]


# --- criterion 9: reset ---------------------------------------------------------


def test_reset_allows_fresh_play_of_same_content() -> None:
    tracker = SessionTracker()
    assert _kinds(tracker.seed(ENTITY, _state(TRACK_A))) == ["play"]
    tracker.reset()
    fresh = tracker.feed(ENTITY, _state(TRACK_A, "playing", media_position=50), _state(TRACK_A))
    assert _kinds(fresh) == ["play"]


def test_reset_clears_skip_eligibility() -> None:
    tracker = SessionTracker()
    tracker.seed(ENTITY, _state(TRACK_A))
    tracker.reset()
    transitions = tracker.feed(
        ENTITY,
        _state(TRACK_A, "playing", media_position=5, media_duration=200),
        _state(TRACK_B, "playing", title="Next"),
    )
    assert _kinds(transitions) == ["play"]
