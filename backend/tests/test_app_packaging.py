"""HA app packaging contract (unit-01; review round 1 findings F1/F2).

Guards requirements that live in the HA app docs, not in the app code:

- home-assistant-apps docs, "App Dockerfile": when the image is not built by
  the Home Assistant GitHub builder actions, the Dockerfile must carry the
  `io.hass.version` / `io.hass.type` / `io.hass.arch` labels. The builder now
  exists (`.github/workflows/build-image.yaml`, app-distribution unit-03: the
  pinned `home-assistant/builder` actions build and push the image on a `v*`
  tag push or `workflow_dispatch`), so the builder supplies those labels for
  the published image — but they must STILL be present in the Dockerfile,
  because manual and `docker compose` builds remain the supported non-builder
  path and are the only way this image gets built outside that workflow. The
  pins below them are therefore unchanged.
- Same docs, "App configuration": `config.yaml` `version` must match the tag
  of the image the app uses — for a manual build that tag is the version the
  `io.hass.version` label resolves to, and for a builder build it is the tag
  the pushed image gets (`build-image.yaml` pins both to the same
  `helpers/info`-reported version and refuses a `vX.Y.Z` tag that differs).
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
- The Supervisor's file model (#86, owner fork (a) 2026-12-09): the data
  directory is created root-owned on the host and bind-mounted over `/data`,
  and `options.json` is written 0600 root-owned, so the image must not drop
  privileges. The runtime-user pin lives in
  `test_dockerfile_runs_as_root_for_the_supervisor_file_model`.
"""

import ast
import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = REPO_ROOT / "app" / "Dockerfile"
DOCKERIGNORE = REPO_ROOT / ".dockerignore"
CONFIG = REPO_ROOT / "app" / "config.yaml"
BACKEND_APP = REPO_ROOT / "backend" / "app"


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
    # --no-sync is load-bearing (invariant 20): the venv is baked before
    # COPY backend/, so a runtime re-sync would rewrite what the image built
    # for itself. (#86's root runtime removes the old EACCES/restart-loop
    # reason it was pinned, not the requirement — see the Dockerfile.)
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


def test_dockerfile_runs_as_root_for_the_supervisor_file_model():
    """#86 (owner fork (a) 2026-12-09): no USER directive and no sonduit
    system user. The Supervisor creates the host-side data directory as root
    (`supervisor/apps/app.py` `setup_data`) and bind-mounts it over /data with
    no chown anywhere in the mount path (`supervisor/docker/app.py`), and it
    writes /data/options.json 0600 root-owned (`supervisor/utils/json.py`).
    A uid-1000 runtime could neither create the SQLite file nor read the
    configured options — v1.0.0's `error` app state on every Supervised
    install. The root user is also the HA add-on convention (the tutorials'
    base images drop no privileges). Pinning the absence, not the presence,
    is the point: re-adding a non-root USER is what broke 1.0.0 and nothing
    else in the suite could see it (compose mounts a named volume, which
    inherits the image's own ownership; a bind mount does not)."""
    text = DOCKERFILE.read_text()
    directives = [
        line for line in text.splitlines() if re.match(r"^\s*(USER|useradd|chown)\b", line)
    ]
    assert not directives, (
        "app/Dockerfile drops privileges again ("
        + "; ".join(directives)
        + ") — see #86: a non-root runtime cannot write the root-owned, "
        "bind-mounted /data nor read the 0600 /data/options.json"
    )
    # Harness self-check (AGENTS.md negative-result rule): the scan above is
    # only a claim about absence if it sees a known-present directive.
    assert re.search(r"^\s*RUN\s+mkdir\s+-p\s+/data\s*$", text, re.M), (
        "mkdir -p /data missing from app/Dockerfile — the compose and dev-host "
        "path depends on it, and it is the anchor this test's self-check reads"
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


# ------------------------------------------------- app-distribution U1 additions


# The dev-only allowlist (app-distribution intent D6): Supervisor-injected
# (`SUPERVISOR_TOKEN`) or dev-host-only (the `HA_*` connection trio, the
# `SONDUIT_STATIC_DIR` static override), so these stay out of the UI on
# purpose. Anything NOT here and NOT an option is a drift bug.
DEV_ONLY_ENV_VARS = frozenset(
    {
        "HA_WS_URL",
        "HA_BASE_URL",
        "HA_ACCESS_TOKEN",
        "SUPERVISOR_TOKEN",
        "SONDUIT_STATIC_DIR",
    }
)


def _is_environ_expr(node: ast.expr) -> bool:
    """True for ``os.environ`` or a local named ``environ`` (the parameter form
    the app factory passes ``os.environ`` into)."""
    while isinstance(node, ast.Attribute):
        if node.attr == "environ":
            return True
        node = node.value
    return isinstance(node, ast.Name) and node.id == "environ"


def _environ_read(node: ast.AST) -> tuple[str, ast.expr] | None:
    """``(form, name-expression)`` for an environment READ node, else None.

    Covers ``os.environ.get(NAME)``, ``environ.get(NAME)``, ``os.getenv(NAME)``
    and ``environ[NAME]`` — every way this backend can pull a value out of the
    environment. ``environ[NAME] = value`` is a WRITE (the bridge in
    ``app/ha_options.py``) and is not a read.
    """
    if isinstance(node, ast.Call):
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr == "get" and _is_environ_expr(func.value):
            return "environ.get", node.args[0] if node.args else func
        if isinstance(func, ast.Name) and func.id == "getenv":
            return "getenv", node.args[0] if node.args else func
        if (
            isinstance(func, ast.Attribute)
            and func.attr == "getenv"
            and isinstance(func.value, ast.Name)
            and func.value.id == "os"
        ):
            return "os.getenv", node.args[0] if node.args else func
        return None
    if (
        isinstance(node, ast.Subscript)
        and isinstance(node.ctx, ast.Load)
        and _is_environ_expr(node.value)
    ):
        return "environ[]", node.slice
    return None


def _env_read_names(root: Path) -> tuple[dict[str, list[str]], list[str]]:
    """``({env name: ["relpath:lineno", ...]}, [unresolved descriptions])`` for
    every environment read under ``root``.

    The read forms are the four accepted by ``_environ_read``. The name is a
    string literal *or* a same-module constant
    (``STREAM_BASE_URL_ENV = "MA_STREAM_BASE_URL"`` — most reads in this
    codebase pass one), so the constants are resolved from each module's
    top-level assignments; a literal-only scan would see 6 of the 17 names and
    could not pin the option-backed names at all. Helpers that take an
    ``environ`` *argument* (`app/ha_options.apply_options_file`,
    `app/main._playback_events_enabled`) are not env reads themselves, but the
    names read through that argument are pinned the same way — they are what
    the app-factory call sites pass ``os.environ`` for.

    A read whose name cannot be resolved is reported in ``unresolved`` rather
    than skipped: failing closed is the point, since a skipped read is exactly
    the UI-less drift this test exists to catch.
    """
    names: dict[str, list[str]] = {}
    unresolved: list[str] = []
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        constants: dict[str, str] = {}
        for node in tree.body:
            if isinstance(node, ast.Assign):
                targets, value = node.targets, node.value
            elif isinstance(node, ast.AnnAssign):
                targets, value = [node.target], node.value
            else:
                continue
            if (
                len(targets) == 1
                and isinstance(targets[0], ast.Name)
                and isinstance(value, ast.Constant)
                and isinstance(value.value, str)
            ):
                constants[targets[0].id] = value.value
        for node in ast.walk(tree):
            read = _environ_read(node)
            if read is None:
                continue
            form, arg = read
            reason: str | None = None
            name: str | None = None
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                name = arg.value
            elif isinstance(arg, ast.Name):
                name = constants.get(arg.id)
                if name is None:
                    reason = f"{arg.id} is not a same-module string constant"
            else:
                reason = "the name is not a literal or a same-module constant"
            location = f"{path.relative_to(REPO_ROOT)}:{node.lineno}"
            if name is None:
                expr = ast.unparse(arg)[:60]
                unresolved.append(f"{location} {form}({expr}) — {reason}")
                continue
            names.setdefault(name, []).append(location)
    return names, unresolved


def test_ma_stream_option_has_exact_default_str_schema_and_why_comment():
    # U01's own option (completion criterion 1), pinned the way U6 pinned its
    # two: the quoted empty string is load-bearing, not cosmetic — an
    # unquoted YAML `null` reaches the bridge as a non-string, and the
    # empty-vs-set distinction is what keeps app/ma/config.py's port+2
    # derivation as the default behaviour.
    text = CONFIG.read_text()
    options = {key: raw for key, raw, _ in _block_entries(text, "options")}
    schema = {key: raw for key, raw, _ in _block_entries(text, "schema")}
    assert "MA_STREAM_BASE_URL" in options, "MA_STREAM_BASE_URL missing from the options block"
    assert options["MA_STREAM_BASE_URL"] == '""', (
        "MA_STREAM_BASE_URL default must be the quoted empty string"
    )
    assert schema.get("MA_STREAM_BASE_URL") == "str", "MA_STREAM_BASE_URL schema must be str"
    entries = {key: (raw, index) for key, raw, index in _block_entries(text, "options")}
    _, key_line = entries["MA_STREAM_BASE_URL"]
    assert _why_comment_above(text.splitlines(), key_line), (
        "MA_STREAM_BASE_URL has no WHY comment above it"
    )


def test_every_env_var_the_backend_reads_is_a_ui_option_or_dev_only():
    # app-distribution intent D6: config-UI parity is pinned, not
    # aspirational. Every variable the backend reads is either an app option
    # — an `options:` key of app/config.yaml, which the Supervisor writes to
    # /data/options.json and the invariant-20 bridge exports under its own
    # name (app/ha_options.py) — or a pinned dev-only name. A new read of a
    # name in neither set fails here, so env config cannot drift back
    # UI-less. Self-updating against the `options:` block: U05's option
    # additions need no edit to this test.
    reads, unresolved = _env_read_names(BACKEND_APP)
    # Harness guard (AGENTS.md negative-result rule): before asserting the
    # absence of unlisted names, show the scanner sees known-present ones —
    # one literal read and one module-constant read.
    assert {"SONDUIT_STATIC_DIR", "MA_BASE_URL", "MA_STREAM_BASE_URL"} <= set(reads), sorted(reads)
    options = set(_block_keys(CONFIG.read_text(), "options"))
    assert options, "options block not parsed"
    outside = sorted(set(reads) - options - DEV_ONLY_ENV_VARS)
    # One message for both failure kinds: a contributor's question is "what did
    # I have to pin?", and an unnamed read needs the same answer as an unlisted
    # one. Reporting them separately would make the first failure hide the rest.
    problems = list(unresolved) + [
        f"{name} ({', '.join(reads[name])}) is neither an app option nor dev-only"
        for name in outside
    ]
    assert not problems, (
        "unpinned environment reads: "
        + "; ".join(problems)
        + " — add it to app/config.yaml options+schema, or to DEV_ONLY_ENV_VARS"
        " with the Supervisor-injected/dev-host WHY"
    )


# ------------------------------------------------- app-distribution U2 additions

REPOSITORY_MANIFEST = REPO_ROOT / "repository.yaml"

# unit-02 frozen contract / intent F7 verbatim (the D-approved defaults).
# `url` is the store listing's homepage link (Supervisor Repository.url =
# data[url], else the URL the operator added — store/repository.py:95-97), not
# the clone source: the repository ID is sha1(source)[:8] of the string TYPED in
# the add-repository dialog, lowercased first (store/utils.py:12-15), and that
# typed string is also the git clone URL. So the exact-string discipline that
# actually decides whether an install works lives in README/long_description;
# this pin keeps the homepage honest and consistent with `image`. `maintainer`
# uses the GitHub noreply address so the contact is real without publishing a
# personal one.
REPOSITORY_MANIFEST_KEYS = {
    "name": "Sonduit",
    "url": "https://github.com/jptrsn/sonduit",
    "maintainer": "jptrsn <jptrsn@users.noreply.github.com>",
}


# A quoted value is opaque (a `#` inside it survives); a bare value may carry a
# trailing comment, which needs whitespace before the `#` to be a comment.
# Mirrors what _block_keys/_block_entries tolerate for their own blocks.
_TOP_LEVEL_ENTRY = re.compile(
    r"""^(?P<key>[A-Za-z_][A-Za-z0-9_]*):\s*
        (?:"(?P<dq>[^"]*)"|'(?P<sq>[^']*)'|(?P<raw>.*?))
        (?:\s+\#.*)?\s*$""",
    re.VERBOSE,
)


def _top_level_entries(text: str) -> dict[str, str]:
    """`{key: value}` for the unindented `key: value` lines of a flat YAML
    mapping — whole-line and trailing comments skipped, quotes stripped.

    A quoted value is opaque, so `maintainer: "a#b" # contact` yields `a#b`
    rather than `a`. Dependency-free like the other parsers in this module."""
    entries: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = _TOP_LEVEL_ENTRY.match(line)
        if not match:
            continue
        groups = match.groupdict()
        value = next(
            (groups[name] for name in ("dq", "sq", "raw") if groups[name] is not None),
            "",
        )
        entries[groups["key"]] = value.strip()
    return entries


def test_repository_yaml_present_and_valid():
    # Intent F7 (HA apps docs, "Repository configuration"): a repo without
    # `repository.yaml` at its root is not loaded as an app repository at all,
    # so this file gates every store install — U03's image and U06's runbook
    # are unreachable without it. Pinned because nothing in the app code can
    # notice its absence: the failure is a Supervisor-side "repo not found".
    #
    # Harness self-check first (AGENTS.md negative-result rule): confirm the
    # parser sees what it claims about a file BEFORE trusting what it reports
    # about the real one. A trailing comment must not leak into the value —
    # round-1 review F2 found it did, turning `url: "…" # note` into a wrong
    # *value* failure — and a `#` inside quotes must survive intact.
    probe = _top_level_entries(
        'name: "Sonduit" # store name\nurl: https://x/y # homepage\n'
        'maintainer: "a#b" # contact\n# whole-line comment\n\nslug: extra\n'
    )
    assert probe == {
        "name": "Sonduit",
        "url": "https://x/y",
        "maintainer": "a#b",
        "slug": "extra",
    }, f"parser self-check failed: {probe}"
    assert REPOSITORY_MANIFEST.exists(), (
        "repository.yaml missing at the repository root — the Supervisor will not add "
        "this repo as an app source (intent F7)"
    )
    entries = _top_level_entries(REPOSITORY_MANIFEST.read_text())
    # The three required keys are asserted present before any claim about the
    # absence of other keys.
    for key, value in REPOSITORY_MANIFEST_KEYS.items():
        assert entries.get(key), f"repository.yaml {key} is missing or empty"
        assert entries[key] == value, (
            f"repository.yaml {key} must be {value!r}, got {entries.get(key)!r}"
        )
    extra = sorted(set(entries) - set(REPOSITORY_MANIFEST_KEYS))
    assert not extra, (
        f"unexpected keys in repository.yaml: {extra} — the app-repository manifest"
        " carries exactly name, url and maintainer"
    )
    # Corroboration rather than a tautology: `url` is the store listing's
    # homepage and `image` is the pull source, so they must name the same GitHub
    # project — a one-sided owner rename leaves the store page linking to a repo
    # that is not where the app's image comes from. (The manifest `url` is NOT
    # the pull path: Supervisor's Repository.url is display metadata falling
    # back to the operator-typed source, store/repository.py:95-97.)
    config = _top_level_entries(CONFIG.read_text())
    image = config.get("image")
    assert image, "image key missing from app/config.yaml"
    owner = image.rsplit("/", 1)[0].removeprefix("ghcr.io/")
    assert entries["url"] == f"https://github.com/{owner}/sonduit", (
        "repository.yaml url (the store homepage) must name the same GitHub project as"
        f" app/config.yaml image {image!r}"
    )
    # D1: the app folder stays `app/`. The Supervisor finds apps at any depth
    # (intent D1), so folder/slug alignment is convention, not a requirement —
    # these two lines document that the folder is `app/` while the slug is
    # `sonduit`, and that moving it (churning this module's frozen path
    # constants) buys nothing at install time.
    assert config.get("slug") == "sonduit", "app/config.yaml slug must stay 'sonduit' (D1)"
    assert config.get("name") == "Sonduit", "app/config.yaml name must stay 'Sonduit' (D1)"
