"""Standalone Music Assistant command-API stub for the Playwright e2e (D10).

Test-only, run as ``python -m tests.mock_ma_server --port N`` from
``backend/``. Serves the single ``POST /api`` command-dispatch contract of
MA 2.10.x (invariant 18) against the *existing* fixture data in
``tests.ma_fixtures`` — the dispatch is the same ``MockMA.handler`` the
pytest suite drives, so the e2e exercises identical fixture behaviour.
The unit-01 queue/player seam (``players/all``, ``music/item_by_uri``,
``player_queues/play_media``/``get_active_queue``/``items``,
``players/cmd/{action}``) needs no extra code here: the state machine and
the null/JSON-vs-plain-text error mapping all live in ``MockMA.handler``
and this module forwards both verbatim.

No app runtime imports: this is a second process next to the real uvicorn
app, and it must not be able to touch app code paths. ``tests/`` stays a
namespace package (no ``__init__.py``).
"""

import argparse

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from tests.ma_fixtures import MockMA

app = FastAPI(title="Sonduit mock MA")

# One instance: same defaults the pytest fixture uses (fail=None,
# search_results=None -> SEARCH, providers=PROVIDERS).
_mock = MockMA()

# The handler only reads ``request.content``; the URL is nominal.
_DISPATCH_URL = "http://mock-ma.local/api"


@app.post("/api", response_model=None)
async def command(request: Request) -> JSONResponse | PlainTextResponse:
    body = await request.body()
    ma_request = httpx.Request("POST", _DISPATCH_URL, content=body)
    ma_response = _mock.handler(ma_request)
    if ma_response.status_code >= 400:
        # MA failures are plain-text HTTP errors (invariant 18).
        return PlainTextResponse(ma_response.text, status_code=ma_response.status_code)
    return JSONResponse(ma_response.json())


def main() -> None:
    parser = argparse.ArgumentParser(description="Mock MA command API for e2e runs")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=12291)
    args = parser.parse_args()
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
