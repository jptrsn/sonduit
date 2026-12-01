"""HA app packaging contract (unit-01; review round 1 findings F1/F2).

Guards requirements that live in the HA app docs, not in the app code:

- home-assistant-apps docs, "App Dockerfile": when the image is not built by
  the Home Assistant GitHub builder actions, the Dockerfile must carry the
  `io.hass.version` / `io.hass.type` / `io.hass.arch` labels. The builder
  does not exist in this repo (`.github/workflows/ci.yaml` runs gates only),
  so the Dockerfile is the only image source and the labels must be in it.
- Same docs, "App configuration": `config.yaml` `version` must match the tag
  of the image the app uses — for a manual build that tag is the version the
  `io.hass.version` label resolves to.
- The compose build context is the repo root and `COPY backend/ ./` runs
  after `uv sync --frozen --no-dev`, so dev-host state inside `backend/`
  (the venv with its host interpreter symlinks, tool caches, tests) would
  otherwise be shipped into the image and overwrite what the image built
  for itself; `.dockerignore` must keep it out of the context.
- HA app docs, "App script" (unit-04 review round 1, finding F1): the
  Supervisor writes app options to `/data/options.json` and the app's own
  script consumes them — there is no Supervisor-side injection into the
  environment. The image CMD must therefore run the bridge entrypoint
  (`app.ha_options`), not uvicorn directly, and the entrypoint must exec
  uvicorn in the exact form the image was verified with (unit-01 report).
"""

import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = REPO_ROOT / "app" / "Dockerfile"
DOCKERIGNORE = REPO_ROOT / ".dockerignore"
CONFIG = REPO_ROOT / "app" / "config.yaml"


def _labels(text: str) -> dict[str, str]:
    joined = text.replace("\\\n", " ")
    labels: dict[str, str] = {}
    for line in joined.splitlines():
        match = re.match(r"^\s*LABEL\s+(.+)$", line)
        if not match:
            continue
        for pair in match.group(1).split():
            if "=" in pair:
                key, _, value = pair.partition("=")
                labels[key] = value.strip('"')
    return labels


def _config_version() -> str:
    match = re.search(r"^version:\s*[\"']?([^\"'\n#]+)[\"']?", CONFIG.read_text(), re.M)
    assert match, "version key missing from app/config.yaml"
    return match.group(1).strip()


def test_dockerfile_carries_io_hass_labels():
    labels = _labels(DOCKERFILE.read_text())
    assert labels.get("io.hass.type") == "app"
    assert {"amd64", "aarch64"} <= set(labels.get("io.hass.arch", "").split("|"))
    assert labels.get("io.hass.version")


def test_dockerfile_version_label_matches_config_version():
    text = DOCKERFILE.read_text()
    version = _labels(text)["io.hass.version"]
    if version.startswith("$"):
        # Manual builds pass no build args, so the ARG default is what lands
        # in the image; it must still match config.yaml `version`.
        match = re.search(rf"^ARG\s+{version[1:]}=(\S+)$", text, re.M)
        assert match, f"build arg {version} is not defined in the Dockerfile"
        version = match.group(1)
    assert version == _config_version()


def test_dockerfile_cmd_runs_the_options_bridge_entrypoint():
    text = DOCKERFILE.read_text()
    match = re.search(r"^CMD\s+(\[.*\])\s*$", text, re.M)
    assert match, "CMD missing from app/Dockerfile"
    cmd = json.loads(match.group(1))
    # --no-sync is load-bearing (invariant 20): without it the non-root
    # runtime hits EACCES re-syncing the root-owned baked venv.
    assert cmd == [
        "uv",
        "run",
        "--frozen",
        "--no-sync",
        "python",
        "-m",
        "app.ha_options",
    ]


def test_entrypoint_execs_the_verified_uvicorn_form():
    # The entrypoint must exec uvicorn in the exact form the image was
    # verified with (unit-01 report); this keeps the form answerable
    # even though the CMD no longer spells it out.
    from app.ha_options import UVICORN_ARGS

    assert UVICORN_ARGS == (
        "-m",
        "uvicorn",
        "app.main:create_app",
        "--factory",
        "--host",
        "0.0.0.0",
        "--port",
        "8099",
    )


def test_dockerignore_keeps_dev_host_state_out_of_the_build_context():
    entries = {
        line.strip()
        for line in DOCKERIGNORE.read_text().splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    missing = {
        ".venv",
        "backend/.venv",
        "**/__pycache__/",
        "**/.ruff_cache/",
        "**/.pytest_cache/",
        "backend/tests/",
    } - entries
    assert not missing, f".dockerignore missing entries: {sorted(missing)}"


def _block_keys(text: str, block: str) -> list[str]:
    """Top-level keys of a `block:` mapping, two-space indent, terminated
    by the next unindented content line (dependency-free, file style)."""
    keys: list[str] = []
    in_block = False
    for line in text.splitlines():
        if re.match(rf"^{block}:\s*(#.*)?$", line):
            in_block = True
            continue
        if not in_block:
            continue
        match = re.match(r"^  ([A-Za-z_][A-Za-z0-9_]*):", line)
        if match:
            keys.append(match.group(1))
        elif line.strip() and not line.startswith((" ", "#")):
            break
    return keys


def test_every_option_has_a_schema_entry():
    # PR #29 review round 1/2 (home-assistant-apps "App configuration"):
    # the Supervisor validates and presents options via `schema` -- an
    # option missing there cannot be set through the supported flow
    # (documented "Option '...' does not exist in the schema"). B1's
    # operator duty depends on SONDUIT_INGRESS_ALLOWLIST being settable,
    # so the class is pinned, not just the one key.
    text = CONFIG.read_text()
    options = _block_keys(text, "options")
    assert options, "options block not parsed"
    assert set(options) <= set(_block_keys(text, "schema")), (
        f"options without schema entries: {sorted(set(options) - set(_block_keys(text, 'schema')))}"
    )


def _block_entries(text: str, block: str) -> list[tuple[str, str, int]]:
    """(key, raw value as written, zero-based line index) triples for a
    `block:` mapping -- same parsing rules as _block_keys, but keeping the
    value verbatim (quotes included) and the line position for the
    WHY-comment check."""
    entries: list[tuple[str, str, int]] = []
    in_block = False
    for index, line in enumerate(text.splitlines()):
        if re.match(rf"^{block}:\s*(#.*)?$", line):
            in_block = True
            continue
        if not in_block:
            continue
        match = re.match(r"^  ([A-Za-z_][A-Za-z0-9_]*):\s*(.*?)\s*$", line)
        if match:
            entries.append((match.group(1), match.group(2), index))
        elif line.strip() and not line.startswith((" ", "#")):
            break
    return entries


def _why_comment_above(lines: list[str], key_line: int) -> bool:
    """True if a `#` comment line sits within the 3 lines above the key."""
    return any(
        0 <= key_line - offset < len(lines) and lines[key_line - offset].lstrip().startswith("#")
        for offset in range(1, 4)
    )


# unit-05 frozen contract (ha-media-player-bridge, invariant 20): the two
# HA-bridge options below are pinned in app/config.yaml -- exact defaults,
# str schema, WHY comment -- because they gate the intent's only privacy-
# relevant emission (sonduit_playback, D4) and its only MA-write surface
# (playlist mirror, D5).


def test_ha_bridge_options_have_exact_defaults():
    # Defaults must match the code defaults in app/main.py exactly:
    # _playback_events_enabled defaults ON ("true"),
    # _playlist_mirror_enabled defaults OFF ("false", invariant 20).
    # Quoted in the file so Supervisor sees strings, not booleans.
    values = {key: raw for key, raw, _ in _block_entries(CONFIG.read_text(), "options")}
    assert values.get("SONDUIT_HA_PLAYBACK_EVENTS") == '"true"'
    assert values.get("SONDUIT_MA_PLAYLIST_MIRROR") == '"false"'


def test_ha_bridge_options_have_str_schema():
    schema = {key: raw for key, raw, _ in _block_entries(CONFIG.read_text(), "schema")}
    assert schema.get("SONDUIT_HA_PLAYBACK_EVENTS") == "str"
    assert schema.get("SONDUIT_MA_PLAYLIST_MIRROR") == "str"


def test_ha_bridge_options_carry_why_comments():
    # Repo convention (Subsonic/B1 blocks above): each option key line is
    # preceded by its WHY comment, so the defaults stay answerable.
    text = CONFIG.read_text()
    lines = text.splitlines()
    entries = {key: (raw, index) for key, raw, index in _block_entries(text, "options")}
    for key in ("SONDUIT_HA_PLAYBACK_EVENTS", "SONDUIT_MA_PLAYLIST_MIRROR"):
        assert key in entries, f"{key} missing from the options block"
        _, key_line = entries[key]
        assert _why_comment_above(lines, key_line), f"{key} has no WHY comment above it"


# ------------------------------------------------- local-file-sync U6 additions


def _map_entries(text: str) -> list[dict[str, str]]:
    """The `map:` list as dicts of its scalar keys (list items are
    `- key: value` plus `  key: value` continuation lines; comments and the
    blank-line style of this file are tolerated). Dependency-free like the
    other parsers in this module."""
    entries: list[dict[str, str]] = []
    in_block = False
    for line in text.splitlines():
        if re.match(r"^map:\s*(#.*)?$", line):
            in_block = True
            continue
        if not in_block:
            continue
        if line.strip() and not line.startswith((" ", "#")):
            break
        item = re.match(r"^\s*- ([A-Za-z_][A-Za-z0-9_]*):\s*(.*?)\s*$", line)
        if item:
            entries.append({item.group(1): item.group(2)})
            continue
        member = re.match(r"^\s+([A-Za-z_][A-Za-z0-9_]*):\s*(.*?)\s*$", line)
        if member and entries:
            entries[-1][member.group(1)] = member.group(2)
    return entries


def test_map_carries_the_data_and_media_entries():
    # U6's frozen addition: the media map entry (U4's D4 mount target) —
    # {type: media, path: /media}, read-only per intent-8 fact 5's DEFAULT,
    # hence NO read_only key anywhere in the block (an explicit key would be
    # a second source of truth about the mount's direction). The pre-existing
    # data entry keeps its position.
    entries = _map_entries(CONFIG.read_text())
    assert entries == [
        {"type": "data", "path": "/data"},
        {"type": "media", "path": "/media"},
    ], entries


def test_sync_options_have_exact_defaults_and_str_schema():
    # The two sync options U6's config.yaml owns: U4's media path (the
    # mount dir) and the B3-amendment scan root (D-A1, human-approved
    # 2026-11-25 — "the entry rides U6"). Empty defaults are the honest-off
    # shape both code readers demand (file_meta budget_unsupported /
    # eligibility nothing-eligible), quoted so Supervisor sees strings, and
    # both schema'd str (the option->schema class pin above).
    text = CONFIG.read_text()
    options = {key: raw for key, raw, _ in _block_entries(text, "options")}
    schema = {key: raw for key, raw, _ in _block_entries(text, "schema")}
    for key in ("SONDUIT_SYNC_MEDIA_PATH", "SONDUIT_MA_LOCAL_PATH"):
        assert key in options, f"{key} missing from the options block"
        assert options[key] == '""', f"{key} default must be the quoted empty string"
        assert schema.get(key) == "str", f"{key} schema entry must be str"
    lines = text.splitlines()
    entries = {key: (raw, index) for key, raw, index in _block_entries(text, "options")}
    for key in ("SONDUIT_SYNC_MEDIA_PATH", "SONDUIT_MA_LOCAL_PATH"):
        _, key_line = entries[key]
        assert _why_comment_above(lines, key_line), f"{key} has no WHY comment above it"
