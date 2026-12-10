---
status: completed
workflow: default
depends_on: [unit-05-ma-signin-flow]
discipline: backend
---

# Unit 06: First-Install Runbook + Operator Duties + MVP Smoke

This intent's purpose is a running MVP on a real HAOS instance; everything
a human must do (repo/package visibility F10, tag push, option values, the
blocker-file operator duties) belongs in one executable document, so the
trial has zero unanswered questions. Precedent: local-file-sync U06
(journey + docs) and the B3 two-curl residual.

## Frozen contract

- New `docs/install-ha.md`, operator-executable top to bottom, each step
  with the expected observable result:
  1. **Prereqs:** HAOS + the Music Assistant app installed and onboarded;
     note: do not update MA mid-trial — the MA facts this repo pins are
     2.10.6/2.10.13-class (B3 amendment ran live on 2.10.14), MA 2.10.x
     current; an MA version jump re-opens the amendment's facts (pointer to
     `.agent/reports/pr53-b3-fork-a-amendment-proposal.md` refresh
     procedure).
  2. **Human gates (distribution-duties issue):** repository public;
     `repository.yaml` present (U02); image tag pushed by tag (U03);
     GHCR package public (F10, `gh api -X PATCH
     /user/packages/container/sonduit -f visibility=public` or the web UI)
     — anonymous pull check command included.
  3. **Add + install:** My-Home-Assistant add-repository link (same URL as
     U02's badge), install from the store, ingress panel appears.
  4. **Options (configuration UI only — the U01 parity claim):** table of
     every option with a recommended first-install value and the why,
     incl. the B1 duty `SONDUIT_INGRESS_ALLOWLIST: 172.30.32.2` plus the
     sync-client's LAN IP (blockers B1 D7 semantics), MA connect via the
     U05 Connect button (or `MA_ACCESS_TOKEN` override), `MA_BASE_URL`
     default verification step (try `http://homeassistant:2291`; the
     live-verified alternative `http://d5369777_music_assistant:8095` per
     intent F9), `MA_STREAM_BASE_URL` only if LAN players must reach the
     stream server directly, and `SONDUIT_SYNC_MEDIA_PATH` /
     `SONDUIT_MA_LOCAL_PATH` set-up for offline sync per
     `docs/offline-sync.md`.
  5. **Smoke checklist (each a concrete check with expected result):**
     panel loads under ingress (invariant 14); `/api/health`; Status page
     shows connected; browse library; create a playlist; smart-playlist
     materialize; play to a MA player (events on, `sonduit_playback`
     visible in developer events); B3 residual two-curl check (the exact
     commands from blockers B3 with `SONDUIT_MA_LOCAL_PATH` set to the
     real scan root); sync manifest endpoint spot-check; stats rows
     appear; Surprise Me returns items; whoami shows the ingress user.
  6. **Upgrade path:** tag bump → `vX.Y.Z` + config version bump PR;
     update via the app store.
- `.agent/blockers.md`: B1 and B3 entries gain a pointer line to
  `docs/install-ha.md` (duty-tracking only — no other blockers edits;
  blockers are human-owned, this unit's diff is exactly the pointer lines,
  reviewer checks nothing else changed).
- README "Install on Home Assistant" section links this doc.

## Scope

`docs/install-ha.md` (new), `.agent/blockers.md` (pointer lines only),
`README.md` (link). No code. (Doc presence is reviewed, not tested —
repo has no markdown gate; the checklist steps must be concrete commands,
reviewer checks executability.)

## Build steps

1. Draft the doc against this unit's contract; every step verifiable by
   the human following it, no "TBD".
2. Blockers pointer lines + README link.
3. Backend trio (unchanged code, prove it).

## Completion Criteria

- [ ] `docs/install-ha.md` exists and covers all six sections with
      concrete commands/expected outputs, including the F9 MA_BASE_URL
      decision step, the B1 allowlist value, the B3 two-curl commands
      (copied from blockers B3, not re-derived), and the MA version-hold
      note.
- [ ] `.agent/blockers.md` diff is pointer lines only.
- [ ] README links the runbook.
- [ ] Backend trio green (no code touched).
- [ ] Phase report in `.agent/reports/` (sonduit-phase-report skill).
- NOT VERIFIED (human, distribution-duties issue): executing the runbook
  end-to-end on the user's HAOS instance — this is the MVP trial itself.
