"""HA app-options bridge (unit-04 review round 1, finding F1).

Guards the mechanism the HA app docs actually document (developers.
home-assistant.io/docs/apps/configuration, "App script"; tutorial
"Bonus: Working with app options"): the Supervisor writes app options
to /data/options.json and the app's own script consumes them — there is
no Supervisor-side injection into the container environment. The bridge
is the image entrypoint (app.ha_options); these tests exercise its pure
mapping with temp files, per unit-04's scope line "App-level config
(HA app options / env): read with sane defaults, documented in
app/long_description.md".
"""

import json
import os
import sys

import pytest

from app.ha_options import UVICORN_ARGS, apply_options_file, main


def test_missing_options_file_leaves_environment_untouched(tmp_path):
    # Dev host: no /data/options.json exists — plain env vars, as today.
    environ = {"MA_BASE_URL": "http://env:2291", "SONDUIT_DATA_DIR": "/data"}
    applied = apply_options_file(tmp_path / "options.json", environ)
    assert applied == {}
    assert environ == {"MA_BASE_URL": "http://env:2291", "SONDUIT_DATA_DIR": "/data"}


def test_non_blank_options_override_existing_environment(tmp_path):
    path = tmp_path / "options.json"
    path.write_text(
        json.dumps(
            {
                "MA_BASE_URL": "http://opt:2291",
                "MA_ACCESS_TOKEN": "tok-123",
                "SONDUIT_DATA_DIR": "/data",
            }
        ),
        encoding="utf-8",
    )
    environ = {"MA_BASE_URL": "http://env:2291"}
    applied = apply_options_file(path, environ)
    assert applied == {
        "MA_BASE_URL": "http://opt:2291",
        "MA_ACCESS_TOKEN": "tok-123",
        "SONDUIT_DATA_DIR": "/data",
    }
    assert environ["MA_BASE_URL"] == "http://opt:2291"
    assert environ["MA_ACCESS_TOKEN"] == "tok-123"
    assert environ["SONDUIT_DATA_DIR"] == "/data"


def test_empty_option_leaves_existing_environment_untouched(tmp_path):
    # A user who clears an option in the UI leaves the env default in effect.
    path = tmp_path / "options.json"
    path.write_text(json.dumps({"MA_ACCESS_TOKEN": ""}), encoding="utf-8")
    environ = {"MA_ACCESS_TOKEN": "env-token"}
    applied = apply_options_file(path, environ)
    assert applied == {}
    assert environ == {"MA_ACCESS_TOKEN": "env-token"}


def test_blank_option_leaves_existing_environment_untouched(tmp_path):
    path = tmp_path / "options.json"
    path.write_text(json.dumps({"MA_BASE_URL": "   "}), encoding="utf-8")
    environ = {"MA_BASE_URL": "http://env:2291"}
    applied = apply_options_file(path, environ)
    assert applied == {}
    assert environ == {"MA_BASE_URL": "http://env:2291"}


def test_non_string_option_values_are_skipped(tmp_path):
    # The option schema is str/password, so strings are expected; any other
    # type must not be coerced onto the environment.
    path = tmp_path / "options.json"
    path.write_text(json.dumps({"MA_BASE_URL": 2291, "MA_ACCESS_TOKEN": "tok"}), encoding="utf-8")
    environ: dict[str, str] = {}
    applied = apply_options_file(path, environ)
    assert applied == {"MA_ACCESS_TOKEN": "tok"}
    assert "MA_BASE_URL" not in environ


def test_malformed_json_leaves_environment_untouched(tmp_path):
    # A corrupt options.json must not block app start (unit-03 criterion 6
    # shape: a broken external input degrades to the documented default).
    path = tmp_path / "options.json"
    path.write_text("not json {", encoding="utf-8")
    environ = {"MA_BASE_URL": "http://env:2291"}
    applied = apply_options_file(path, environ)
    assert applied == {}
    assert environ == {"MA_BASE_URL": "http://env:2291"}


def test_non_object_json_leaves_environment_untouched(tmp_path):
    path = tmp_path / "options.json"
    path.write_text(json.dumps(["MA_BASE_URL"]), encoding="utf-8")
    environ = {"MA_BASE_URL": "http://env:2291"}
    applied = apply_options_file(path, environ)
    assert applied == {}
    assert environ == {"MA_BASE_URL": "http://env:2291"}


def test_main_applies_options_then_execs_the_verified_uvicorn_form(
    tmp_path, monkeypatch: pytest.MonkeyPatch
):
    options = tmp_path / "options.json"
    options.write_text(json.dumps({"MA_BASE_URL": "http://opt:2291"}), encoding="utf-8")
    monkeypatch.setenv("MA_BASE_URL", "http://env:2291")

    calls: list[tuple[str, list[str]]] = []

    def fake_execv(path: str, argv: list[str]) -> None:
        calls.append((path, list(argv)))

    monkeypatch.setattr("os.execv", fake_execv)
    main(options)
    assert os.environ["MA_BASE_URL"] == "http://opt:2291"
    assert calls == [(sys.executable, [sys.executable, *UVICORN_ARGS])]


def test_playback_events_option_reaches_the_environment(tmp_path):
    # ha-media-player-bridge unit 03 (D4): the sink option is a plain
    # name→env mapping like every other option — the bridge is generic, but
    # this key is the one main.py reads at pipeline construction, so a
    # "false" written in the UI must land in the environment for it to see.
    path = tmp_path / "options.json"
    path.write_text(json.dumps({"SONDUIT_HA_PLAYBACK_EVENTS": "false"}), encoding="utf-8")
    environ: dict[str, str] = {}
    applied = apply_options_file(path, environ)
    assert applied == {"SONDUIT_HA_PLAYBACK_EVENTS": "false"}
    assert environ["SONDUIT_HA_PLAYBACK_EVENTS"] == "false"
