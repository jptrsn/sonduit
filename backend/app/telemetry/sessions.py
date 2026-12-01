"""Per-player playback session state machine (intent 2, unit 02, step 2).

Pure logic, no I/O, no asyncio: turns the raw ``media_player`` state
dicts (the shape invariant 21 delivers) into play/skip transitions per
the unit's normative semantics (unit-02 Scope "The semantics", intent
D3/D4). Fully deterministic given the event stream.

Resolution boundary (step 1): ``parse_ma_uri`` is shape-only; "only
``media_type == 'track'`` is indexable" (intent D2) is applied here, so
"unresolvable" in the skip rule means "not a track row".

Attribution (multi-user-ui-stats unit 01, D2): a ``Transition`` carries the
HA user id of the state change that produced it, read from the delivered
state dicts' ``context.user_id`` (facts 1-2 — the raw dicts invariant 21
already delivers carry it; user-initiated changes stamp the acting user,
originless ones carry None). Attribution is best-effort truth: a malformed or
missing context yields ``None``, never an invented user, and ``seed``
transitions carry ``None`` because a bootstrap re-announce is not a play
(anyway the pipeline writes no history for a seed).
"""

from dataclasses import dataclass
from typing import Any

from .resolve import MARef, parse_ma_uri, track_fields_from_state

ACTIVE_STATES = ("playing", "buffering")
SESSION_BREAK_STATES = ("idle", "off", "unavailable")


@dataclass(frozen=True)
class Transition:
    """A derived playback transition.

    ``play`` carries the track fields for lazy insertion (``None`` when
    the state lacks a usable title — dropping that play is the pipeline's
    job, intent D5); ``skip`` is identity-only, so ``fields`` is ``None``.

    ``user_id`` is the acting HA user of the state change that drove the
    transition (facts 1-2), ``None`` for an originless change and for every
    seed transition. Last field with a default so every existing
    construction stays green.
    """

    kind: str  # "play" | "skip"
    provider: str
    item_id: str
    fields: dict[str, Any] | None = None
    user_id: str | None = None


@dataclass
class _Session:
    """One entity's current run of a single non-empty media_content_id."""

    content_id: str
    ref: MARef | None
    play_counted: bool


def _state_name(state: dict[str, Any] | None) -> str | None:
    if not isinstance(state, dict):
        return None
    name = state.get("state")
    return name if isinstance(name, str) else None


def _attributes(state: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(state, dict):
        return {}
    attributes = state.get("attributes")
    return attributes if isinstance(attributes, dict) else {}


def _content_id(state: dict[str, Any] | None) -> str | None:
    value = _attributes(state).get("media_content_id")
    return value if isinstance(value, str) and value else None


def _user_id(state: dict[str, Any] | None) -> str | None:
    """The acting HA user of a delivered state dict (facts 1-2).

    ``context.user_id`` rides the serialized state dicts the listener already
    delivers (fact 1); user-initiated changes carry the acting user and
    originless ones carry None (fact 2). Attribution is best-effort truth, so
    anything malformed — a missing context, a non-dict context, a non-string
    ``user_id`` — is the honest ``None``, and this never raises: a malformed
    state must not be able to break the telemetry loop.
    """
    if not isinstance(state, dict):
        return None
    context = state.get("context")
    if not isinstance(context, dict):
        return None
    user_id = context.get("user_id")
    return user_id if isinstance(user_id, str) else None


def _number(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def _track_ref(content_id: str) -> MARef | None:
    """A resolvable track: MA 2.x URI with ``media_type == 'track'`` (D2)."""
    ref = parse_ma_uri(content_id)
    if ref is not None and ref.media_type == "track":
        return ref
    return None


def _early_exit(old_state: dict[str, Any] | None) -> bool:
    """D3 position rule on the interrupting event's ``old_state``.

    ``pos``/``dur`` both present -> ``pos / dur < 0.5``; ``dur`` absent ->
    ``pos < 30``; ``pos`` absent -> no skip. A non-positive ``dur`` is
    treated as absent (the ratio would be undefined).
    """
    attributes = _attributes(old_state)
    pos = _number(attributes.get("media_position"))
    if pos is None:
        return False
    dur = _number(attributes.get("media_duration"))
    if dur is not None and dur > 0:
        return pos / dur < 0.5
    return pos < 30


class SessionTracker:
    """Per-entity play/skip state machine (the unit's normative semantics).

    - A session is a run of one non-empty ``media_content_id`` on one
      entity. It ends when the player reaches ``idle``/``off`` (or
      ``unavailable``), when the content changes or is cleared, or on
      :meth:`reset`.
    - **Play** (max one per session): the first seed/event in which the
      entity is active (``playing``/``buffering``) with a resolvable
      track. Attribute-only churn within the session emits nothing.
    - **Skip** (max one, for the session's track, only if its play was
      counted): the session ends by a content change to a different,
      non-empty ``media_content_id`` (the new content may be
      unresolvable) **and** the interruption was early (D3 rule).
    - Stop (content cleared, player -> ``idle``/``off``) and
      ``unavailable`` end a session **without** a skip.
    """

    def __init__(self) -> None:
        self._sessions: dict[str, _Session] = {}

    def reset(self) -> None:
        """Clear all sessions (used on (re)connect bootstrap)."""
        self._sessions.clear()

    def seed(self, entity_id: str, state: dict[str, Any] | None) -> list[Transition]:
        """Bootstrap from ``get_states``: at most one play, never a skip.

        Re-seeding the same (entity, content) emits nothing. Seed
        transitions carry ``user_id=None`` (frozen contract): a re-announce is
        not an observed user action, and the pipeline writes no history for
        them anyway.
        """
        content_id = _content_id(state)
        if content_id is None:
            self._sessions.pop(entity_id, None)
            return []
        existing = self._sessions.get(entity_id)
        if existing is not None and existing.content_id == content_id:
            return []
        if existing is not None:
            # Seeding never emits a skip: a different prior session just ends.
            del self._sessions[entity_id]
        ref = _track_ref(content_id)
        played = ref is not None and _state_name(state) in ACTIVE_STATES
        self._sessions[entity_id] = _Session(content_id, ref, played)
        if played:
            return [self._play(ref, state)]
        return []

    def feed(
        self,
        entity_id: str,
        old_state: dict[str, Any] | None,
        new_state: dict[str, Any] | None,
    ) -> list[Transition]:
        """Advance the state machine with one state change.

        ``old_state`` is used only for the skip rule's position data (D3);
        session continuity is tracked per entity internally.
        """
        name = _state_name(new_state)
        if name is None or name in SESSION_BREAK_STATES:
            # idle/off/unavailable (or a malformed state): the session
            # ends without a skip.
            self._sessions.pop(entity_id, None)
            return []
        content_id = _content_id(new_state)
        if content_id is None:
            # Content cleared: stop is not a skip.
            self._sessions.pop(entity_id, None)
            return []
        transitions: list[Transition] = []
        session = self._sessions.get(entity_id)
        if session is not None and session.content_id != content_id:
            # The old session ends by a content change to a different,
            # non-empty id (the new content may be unresolvable — a radio
            # stream still counts as "left the track").
            if session.play_counted and session.ref is not None and _early_exit(old_state):
                ref = session.ref
                # The skip is observed on THIS delivery, so its attribution is
                # this delivery's acting user (old_state carries the skipped
                # track's identity, new_state carries the change that left it).
                transitions.append(
                    Transition(
                        kind="skip",
                        provider=ref.provider,
                        item_id=ref.item_id,
                        user_id=_user_id(new_state),
                    )
                )
            session = None
        if session is None:
            ref = _track_ref(content_id)
            played = ref is not None and name in ACTIVE_STATES
            self._sessions[entity_id] = _Session(content_id, ref, played)
            if played:
                transitions.append(self._play(ref, new_state, _user_id(new_state)))
        elif name in ACTIVE_STATES and not session.play_counted and session.ref is not None:
            # First active moment for a resolvable track in this session.
            session.play_counted = True
            transitions.append(self._play(session.ref, new_state, _user_id(new_state)))
        return transitions

    @staticmethod
    def _play(ref: MARef, state: dict[str, Any] | None, user_id: str | None = None) -> Transition:
        # ``user_id`` is passed by feed from the driving state dict; seed
        # leaves it None (frozen contract — a bootstrap re-announce is not an
        # observed user action and the pipeline writes no history for it).
        return Transition(
            kind="play",
            provider=ref.provider,
            item_id=ref.item_id,
            fields=track_fields_from_state(state),
            user_id=user_id,
        )
