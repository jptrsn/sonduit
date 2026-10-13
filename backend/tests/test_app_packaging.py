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
"""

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
