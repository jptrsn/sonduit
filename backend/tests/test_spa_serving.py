"""SPA static serving (intent 4 D1/D2; invariants 10/14 at the serving layer).

Resolution order (D2): ``SONDUIT_STATIC_DIR`` env override →
``<repo-root>/frontend/dist`` (the built SPA) → ``backend/app/static``
(the committed placeholder). Served-artifact parity mirrors
``tests/test_ingress_path.py``'s known-present/known-absent style: a
``base: './'``-shaped build (relative ``./assets/...`` references) must
serve identically at the bare path and under an ``X-Ingress-Path`` prefix.
"""

import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import STATIC_DIR, create_app, resolve_static_dir
from tests.ma_fixtures import MockMA

INGRESS = {"X-Ingress-Path": "/api/sonduit"}

# backend/tests/test_spa_serving.py -> repo root, the same root the
# resolver computes from app/main.py.
REPO_ROOT = Path(__file__).resolve().parents[2]

# Unique to backend/app/static/index.html.
PLACEHOLDER_MARKER = "Scaffold shell"

SPA_HTML = (
    "<!doctype html><html><head><title>Sonduit</title></head>"
    '<body><div id="root"></div><script src="./assets/index-test.js"></script></body></html>'
)
SPA_JS = "const sonduitSpa = 'built artifact';"


def _write_spa_shape(root: Path, marker: str) -> None:
    """An index.html in D1's build shape plus the asset it references."""
    (root / "assets").mkdir(parents=True, exist_ok=True)
    (root / "index.html").write_text(f"<h1>{marker}</h1>{SPA_HTML}")
    (root / "assets" / "index-test.js").write_text(SPA_JS)


@contextmanager
def _spa_client(tmp_path) -> Iterator[TestClient]:
    """TestClient over a fresh create_app — built AFTER the test body has
    arranged the environment (the conftest `client` fixture builds the app
    during fixture setup, i.e. before monkeypatch calls in the test body)."""
    app = create_app(db_path=tmp_path / "sonduit.db", ma_client=MockMA().client())
    with TestClient(app) as client:
        yield client


def test_env_override_serves_its_index(tmp_path, monkeypatch):
    monkeypatch.delenv("SONDUIT_STATIC_DIR", raising=False)
    static = tmp_path / "built-spa"
    _write_spa_shape(static, "ENV-MARKER")
    monkeypatch.setenv("SONDUIT_STATIC_DIR", str(static))

    assert resolve_static_dir() == static
    with _spa_client(tmp_path) as client:
        response = client.get("/")
        assert response.status_code == 200
        assert "ENV-MARKER" in response.text
        assert PLACEHOLDER_MARKER not in response.text

    # Review round 1 (F4): a padded value (e.g. hand-edited into the HA
    # app options) keeps the operator's evident intent instead of silently
    # falling through to the placeholder.
    monkeypatch.setenv("SONDUIT_STATIC_DIR", f"   {static}   ")
    assert resolve_static_dir() == static
    with _spa_client(tmp_path) as client:
        assert client.get("/").status_code == 200


def test_env_override_relative_path_resolves_against_cwd(tmp_path, monkeypatch):
    monkeypatch.delenv("SONDUIT_STATIC_DIR", raising=False)
    _write_spa_shape(tmp_path / "rel-spa", "REL-MARKER")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SONDUIT_STATIC_DIR", "rel-spa")

    assert resolve_static_dir() == Path("rel-spa")
    with _spa_client(tmp_path) as client:
        response = client.get("/")
        assert response.status_code == 200
        assert "REL-MARKER" in response.text


def test_blank_or_non_directory_env_override_falls_through(tmp_path, monkeypatch):
    monkeypatch.delenv("SONDUIT_STATIC_DIR", raising=False)
    if (REPO_ROOT / "frontend" / "dist").exists():
        # Fallback-to-placeholder assertions need the un-built state too.
        pytest.skip("a real frontend/dist build exists; this test needs the un-built state")
    monkeypatch.setenv("SONDUIT_STATIC_DIR", "   ")
    assert resolve_static_dir() == STATIC_DIR

    monkeypatch.setenv("SONDUIT_STATIC_DIR", str(tmp_path / "does-not-exist"))
    assert resolve_static_dir() == STATIC_DIR
    with _spa_client(tmp_path) as client:
        response = client.get("/")
        assert response.status_code == 200
        # Known-present control for the fallback claim: it is the
        # placeholder's own committed content that answers.
        assert PLACEHOLDER_MARKER in response.text


def test_repo_root_frontend_dist_preferred_over_placeholder(tmp_path, monkeypatch):
    monkeypatch.delenv("SONDUIT_STATIC_DIR", raising=False)
    dist = REPO_ROOT / "frontend" / "dist"
    if dist.exists():
        pytest.skip("a real frontend/dist build exists; this test needs the un-built state")
    created_frontend = not (REPO_ROOT / "frontend").exists()
    dist.mkdir(parents=True)
    try:
        _write_spa_shape(dist, "DIST-MARKER")
        assert resolve_static_dir() == dist
        with _spa_client(tmp_path) as client:
            response = client.get("/")
            assert response.status_code == 200
            assert "DIST-MARKER" in response.text
            # Not the placeholder — the build wins (its index keeps the
            # "Sonduit" title, so the title alone cannot distinguish).
            assert PLACEHOLDER_MARKER not in response.text
    finally:
        # Leave the tree exactly as found (frontend/ stays absent in U2;
        # from U3 on it may pre-exist un-built, which the test must not
        # claim to have removed).
        shutil.rmtree(dist, ignore_errors=True)
        if created_frontend:
            (REPO_ROOT / "frontend").rmdir()
    if created_frontend:
        assert not (REPO_ROOT / "frontend").exists()


def test_env_override_wins_over_repo_root_frontend_dist(tmp_path, monkeypatch):
    """Review round 2 (G1): the env-beats-dist precedence — and step 2's
    "dist serves, not the placeholder" — must not vanish with the
    un-built-state skips. Runs in BOTH states: un-built (dist created and
    removed by the test) and built (a real dist is used read-only and left
    untouched)."""
    monkeypatch.delenv("SONDUIT_STATIC_DIR", raising=False)
    frontend = REPO_ROOT / "frontend"
    dist = frontend / "dist"
    if dist.exists() and not (dist / "index.html").is_file():
        # Review round 3 (H1): a stale/empty dist (e.g. an interrupted
        # build) is legitimately preferred by D2 but cannot serve a panel,
        # so this test's serving claim cannot hold in that state.
        pytest.skip("frontend/dist exists but cannot serve a panel (stale build?)")
    created_frontend = not frontend.exists()
    created_dist = not dist.exists()
    try:
        if created_dist:
            dist.mkdir(parents=True)
            _write_spa_shape(dist, "DIST-MARKER")

        assert resolve_static_dir() == dist
        with _spa_client(tmp_path) as client:
            response = client.get("/")
            assert response.status_code == 200
            # A real build's index keeps the "Sonduit" title and never the
            # placeholder's marker, so this half holds in both states.
            assert PLACEHOLDER_MARKER not in response.text
            if created_dist:
                assert "DIST-MARKER" in response.text

        env_dir = tmp_path / "env-spa"
        _write_spa_shape(env_dir, "ENV-WINS-MARKER")
        monkeypatch.setenv("SONDUIT_STATIC_DIR", str(env_dir))
        assert resolve_static_dir() == env_dir
        with _spa_client(tmp_path) as overridden:
            second = overridden.get("/")
            assert second.status_code == 200
            assert "ENV-WINS-MARKER" in second.text
            if created_dist:
                assert "DIST-MARKER" not in second.text
    finally:
        if created_dist:
            shutil.rmtree(dist, ignore_errors=True)
        if created_frontend:
            frontend.rmdir()


def test_placeholder_served_when_no_build_present(tmp_path, monkeypatch):
    monkeypatch.delenv("SONDUIT_STATIC_DIR", raising=False)
    if (REPO_ROOT / "frontend" / "dist").exists():
        pytest.skip("a real frontend/dist build exists; this test needs the un-built state")
    with _spa_client(tmp_path) as client:
        response = client.get("/")
        assert response.status_code == 200
        assert "Sonduit" in response.text
        assert PLACEHOLDER_MARKER in response.text


def test_spa_shape_serves_identically_in_all_ingress_shapes(tmp_path, monkeypatch):
    monkeypatch.delenv("SONDUIT_STATIC_DIR", raising=False)
    _write_spa_shape(tmp_path / "spa", "PARITY-MARKER")
    monkeypatch.setenv("SONDUIT_STATIC_DIR", str(tmp_path / "spa"))

    with _spa_client(tmp_path) as client:
        bare = client.get("/")
        assert bare.status_code == 200
        assert "Sonduit" in bare.text
        assert "./assets/index-test.js" in bare.text

        # Production shape: header present, prefix does not match the
        # request path → no strip, same document.
        production = client.get("/", headers=INGRESS)
        assert production.status_code == 200
        assert production.text == bare.text

        # The browser's asset requests (D1: './assets/...' resolved against
        # the document URL) — bare and prefix-stripped both hit the bytes.
        asset = client.get("/assets/index-test.js")
        assert asset.status_code == 200
        assert asset.text == SPA_JS

        prefixed_asset = client.get("/api/sonduit/assets/index-test.js", headers=INGRESS)
        assert prefixed_asset.status_code == 200
        assert prefixed_asset.text == SPA_JS

        # Known-absent: the prefixed asset path without the header must NOT
        # resolve (the prefix is not a real directory in the static root).
        # Known-present control for this negative: the bare asset above.
        assert client.get("/api/sonduit/assets/index-test.js").status_code == 404


def test_host_exported_static_dir_cannot_break_the_panel(tmp_path):
    """Regression pin (unit-02 report finding): a SONDUIT_STATIC_DIR exported
    on the dev host must not leak into the conftest ``client`` fixture's app
    and redirect its static tests off the placeholder (the PR-8 F1 leak class
    for HA env vars). The host can only set process env, so the simulation is
    a real process-level export, observed through a nested pytest run of the
    static-panel harness (tests/test_ingress_path.py) pointed at an existing
    directory without an index.html — which the unscrubbed resolver serves as
    a 404 and fails those tests (observed before the conftest scrub was
    added)."""
    dist = REPO_ROOT / "frontend" / "dist"
    if dist.exists() and not (dist / "index.html").is_file():
        # Review round 3 (H1): the nested panel tests would 404 on the
        # stale dist for reasons unrelated to the scrub — and their output
        # is the scrub-regression signature; skip rather than misattribute.
        pytest.skip("frontend/dist exists but cannot serve a panel (stale build?)")
    override = tmp_path / "host-exported-static"  # exists, no index.html
    override.mkdir()
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "tests/test_ingress_path.py", "-q"],
            cwd=Path(__file__).resolve().parents[1],
            env={**os.environ, "SONDUIT_STATIC_DIR": str(override)},
            capture_output=True,
            text=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired:
        pytest.fail("nested pytest run hung (120 s timeout)")
    assert result.returncode == 0, (result.stdout + result.stderr)[-2000:]
