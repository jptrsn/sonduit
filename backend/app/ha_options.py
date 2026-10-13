"""Home Assistant app-options bridge: /data/options.json -> environment.

The Supervisor writes the app's configured options to ``/data/options.json``
and does not inject them into the container's environment (HA app docs,
"App script": "/data/options.json contains the user configuration... You
can use Bashio to parse this data"; tutorial "Bonus: Working with app
options": the app's own run script consumes the file). This module is the
image's entrypoint (the Dockerfile CMD runs ``python -m app.ha_options``):
it applies non-empty option values as environment variables under their
names, then execs uvicorn in the exact form the image was verified with
(``uvicorn app.main:create_app --factory``, unit-01 report).

The mapping degrades to a no-op when the file is absent (dev host: plain
env vars, invariants 15/18) or a value is empty, blank, or not a string
(the environment default stays in effect), and a malformed file is logged
and skipped rather than blocking app start (unit-03 criterion 6: an
unreachable dependency must never block app start).
"""

import json
import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

DEFAULT_OPTIONS_PATH = Path("/data/options.json")

# The uvicorn invocation the image was verified with (unit-01 report:
# "the exact Dockerfile CMD form (uvicorn app.main:create_app --factory)
# was verified"). Keep in sync with app/Dockerfile.
UVICORN_ARGS = (
    "-m",
    "uvicorn",
    "app.main:create_app",
    "--factory",
    "--host",
    "0.0.0.0",
    "--port",
    "8099",
)


def apply_options_file(path: str | Path, environ: dict[str, str] | None = None) -> dict[str, str]:
    """Apply the options file at ``path`` to ``environ`` (default: os.environ).

    Only non-blank string values are exported, under the option's own name;
    an absent or malformed file, and empty/blank/non-string values, leave
    the environment untouched. Returns the mapping actually applied.
    """
    if environ is None:
        environ = os.environ
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    try:
        payload = json.loads(raw)
    except ValueError:
        logger.warning("app options file %s is not valid JSON; using the environment as-is", path)
        return {}
    if not isinstance(payload, dict):
        logger.warning(
            "app options file %s is not a JSON object; using the environment as-is", path
        )
        return {}
    applied: dict[str, str] = {}
    for name, value in payload.items():
        if isinstance(value, str) and value.strip():
            environ[str(name)] = value
            applied[str(name)] = value
    return applied


def main(options_path: str | Path = DEFAULT_OPTIONS_PATH) -> None:
    """Entrypoint: apply the options file, then exec uvicorn in its place."""
    applied = apply_options_file(options_path)
    if applied:
        # Names only — MA_ACCESS_TOKEN is a secret and must not be logged.
        logger.info("app options applied from %s: %s", options_path, ", ".join(sorted(applied)))
    os.execv(sys.executable, [sys.executable, *UVICORN_ARGS])


if __name__ == "__main__":
    main()
