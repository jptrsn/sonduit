"""Decision matrix for .github/workflows/factory-gate.yaml.

Stdlib only, so it runs on a stock python3 before the backend exists: the script
under test is extracted the same way the shell would extract it, and the workflow
contract is asserted by text rather than by YAML parsing.
"""
import json, os, re, sys, textwrap, urllib.request
from pathlib import Path

GATE = Path(__file__).resolve().parent.parent / ".github/workflows/factory-gate.yaml"
S = "a" * 40
FOOTER = "\n\nLLM profile: `Q` · Model: `m`"


def load_script():
    text = GATE.read_text()
    # Contract assertions on the raw text: a dropped permission or trigger silently
    # breaks the merge gate and is invisible to every other test here.
    for required in ("statuses: write", "issues: read", "pull-requests: read"):
        assert required in text, f"workflow lost permission {required!r}"
    assert "types: [submitted, edited, dismissed]" in text, "review triggers narrowed"
    assert "MAX_CHANGE_ROUNDS" in text and "PARK_LABEL" in text, "park knobs removed"

    # Assertions on code, not prose: comments legitimately *explain* the things
    # below, so stripping them is what makes "must not be present" assertable.
    code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))

    # The gate must not sit in a concurrency group. The decision is a pure function
    # of the PR's current state, so a group buys no correctness -- and it deadlocked
    # PR #63 for 6h: every GraphQL thread reply GitHub records is a review
    # "submitted" event, so four reply-reviews answered in one burst enqueued four
    # gate runs into one group, GitHub cancelled the QUEUED one (preemption of a
    # queued run happens even with cancel-in-progress: false), a run cancelled before
    # its job starts publishes NO check run, and the reviewer station counts a
    # current-head workflow run whose suite reported nothing (worker.py
    # _latest_workflow_runs). That orphaned `cancelled` conclusion classified the head
    # blocked forever, so the station never started the review the gate awaited.
    assert "concurrency" not in code, (
        "a concurrency block came back: a preempted-while-queued run is cancelled "
        "with no check run and permanently blocks the reviewer station's head gate")
    assert "cancel-in-progress" not in code, "cancel-in-progress came back with it"

    # Developer reply-reviews are COMMENTED shells, not verdicts: they must not spend
    # a run or race a status write against the reviewer's real one. The filter login
    # is tied to REVIEWER_LOGIN so the two cannot drift apart silently.
    login = re.search(r"REVIEWER_LOGIN:\s*(\S+)", code)
    assert login, "REVIEWER_LOGIN vanished"
    assert ("github.event.review.user.login == "
            f"'{login.group(1)}'") in code, (
        "the review-actor filter is missing or no longer matches REVIEWER_LOGIN, so "
        "reply-reviews can preempt or out-write the verdict run")
    start = text.index("python3 - <<'PY'\n") + len("python3 - <<'PY'\n")
    end = text.index("\n          PY", start)
    src = textwrap.dedent(text[start:end])
    compile(src, "gate", "exec")
    return src


CODE = load_script()
# Definitions only: everything above the fail-closed driver, so the helpers can be
# called directly without the script reaching the network.
DEFINITIONS = CODE.split("# Never leave the head without a status")[0]


def gate_namespace():
    os.environ.update({"API": "https://api.invalid/x", "PR": "1", "SHA": S,
                       "REVIEWER_LOGIN": "openhandsbot", "GH_TOKEN": "t",
                       "RUN_URL": "http://run", "MAX_CHANGE_ROUNDS": "3",
                       "PARK_LABEL": "needs-human,needs-host-tools"})
    ns = {"__name__": "gate"}
    exec(DEFINITIONS, ns)
    return ns


def rev(login, state, body, cid=S, sub="2026-01-01T00:00:00Z"):
    return {"user": {"login": login}, "state": state, "body": body,
            "commit_id": cid, "submitted_at": sub}


def run(reviews, labels=(), sha=S, token="openhandsbot", max_rounds="3", boom=None,
        comments=(), park="needs-human,needs-host-tools"):
    calls = []

    class R:
        def __init__(s, x): s.x = x
        def read(s): return s.x
        def __enter__(s): return s
        def __exit__(s, *a): return False

    def fake(req, timeout=None):
        if req.data:
            calls.append(json.loads(req.data)); return R(b"{}")
        u = req.full_url
        if boom and boom in u:
            raise urllib.error.HTTPError(u, 503, "boom", None, None)
        if "/labels" in u:
            return R(json.dumps([{"name": n} for n in labels]).encode())
        if "/comments" in u:
            return R(json.dumps([{"user": {"login": u2}, "created_at": t}
                                 for u2, t in comments]).encode())
        if "/reviews" in u:
            return R(json.dumps(reviews).encode())
        raise AssertionError("unexpected GET " + u)

    os.environ.update({"API": "https://api/REPO", "PR": "1", "SHA": sha,
                       "REVIEWER_LOGIN": token, "GH_TOKEN": "t", "RUN_URL": "http://run",
                       "MAX_CHANGE_ROUNDS": max_rounds, "PARK_LABEL": park})
    real = urllib.request.urlopen
    urllib.request.urlopen = fake
    try:
        exec(CODE, {"__name__": "gate"})
    except SystemExit:
        pass
    finally:
        urllib.request.urlopen = real
    if not calls:
        return ("NO-STATUS", "")
    return (calls[-1]["state"], calls[-1]["context"], calls[-1]["description"])


def check(name, got, exp_state, exp_sub=None):
    state = got[0]
    ok = state == exp_state and (exp_sub is None or exp_sub in got[2])
    print(f"  {'PASS' if ok else 'FAIL'}  {name:26} {state:8} {got[2][:66] if len(got) > 2 else ''}")
    return 0 if ok else 1


fail = 0
print("\n-- verdict tokens --")
fail += check("approved", run([rev("openhandsbot", "COMMENTED", "b\n\n✅ APPROVED")]), "success", "review approved")
fail += check("changes", run([rev("openhandsbot", "COMMENTED", "b\n\n🔄 CHANGES REQUESTED")]), "failure", "review requested changes")
fail += check("maintainer stop", run([rev("openhandsbot", "COMMENTED", "b\n\n🛑 MAINTAINER DECISION REQUIRED")]), "pending", "maintainer decision")
fail += check("inconclusive", run([rev("openhandsbot", "COMMENTED", "b\n\n⏸ INCONCLUSIVE")]), "pending", "inconclusive")
fail += check("no token", run([rev("openhandsbot", "COMMENTED", "b\n\nVERDICT: APPROVE")]), "pending", "no verdict token")
fail += check("approved state", run([rev("openhandsbot", "APPROVED", "E\n\n✅ APPROVED" + FOOTER)]), "success")
fail += check("footer after verdict", run([rev("openhandsbot", "COMMENTED", "f\n\n✅ APPROVED" + FOOTER)]), "success")
# A run marker or markdown decoration after the token is NOT what the worker strips
# (main.py:764-770 strips only the provenance line), so the worker would see no
# verdict. The gate must agree: publishing success there would let the watchdog
# merge a PR no reviewer verdict authorised.
fail += check("marker after verdict", run([rev("openhandsbot", "COMMENTED", "f\n\n✅ APPROVED\n<!-- m -->")]), "pending", "no verdict token")
fail += check("bold decoration", run([rev("openhandsbot", "COMMENTED", "f\n\n**🔄 CHANGES REQUESTED**")]), "pending", "no verdict token")
fail += check("trailing spaces tolerated", run([rev("openhandsbot", "COMMENTED", "f\n\n✅ APPROVED   ")]), "success")
fail += check("blockquote tolerated", run([rev("openhandsbot", "COMMENTED", "f\n\n> ✅ APPROVED")]), "success")
fail += check("footer impersonates", run([rev("openhandsbot", "COMMENTED", "LLM profile: ✅ APPROVED · Model: x\n\nnothing")]), "pending", "no verdict token")
fail += check("null commit_id", run([rev("openhandsbot", "COMMENTED", "✅ APPROVED") | {"commit_id": None}]), "pending", "awaiting")

print("\n-- eligibility --")
fail += check("no reviews", run([]), "pending", "awaiting")
fail += check("foreign login", run([rev("jptrsn", "APPROVED", "✅ APPROVED")]), "pending", "awaiting")
fail += check("stale head", run([rev("openhandsbot", "APPROVED", "✅ APPROVED", cid="b" * 40)]), "pending", "awaiting")
fail += check("dismissed ignored", run([rev("openhandsbot", "DISMISSED", "✅ APPROVED")]), "pending", "awaiting")
fail += check("newest verdict wins", run([
    rev("openhandsbot", "COMMENTED", "✅ APPROVED", sub="2026-01-01T00:00:00Z"),
    rev("openhandsbot", "COMMENTED", "🔄 CHANGES REQUESTED", sub="2026-01-02T00:00:00Z")], max_rounds="9"), "failure")

print("\n-- park: needs-human label --")
fail += check("park label wins over success",
              run([rev("openhandsbot", "COMMENTED", "✅ APPROVED")], labels=["needs-human", "x"]),
              "pending", "parked")
fail += check("park label case-insensitive",
              run([rev("openhandsbot", "COMMENTED", "✅ APPROVED")], labels=["Needs-Human"]),
              "pending", "parked")
# The maintainer's host-QA handoff label must park too: a device/adb/ESP32/emulator/JDK
# block is the one intended stopping condition, and the reviewer cannot label a PR itself.
fail += check("needs-host-tools parks",
              run([rev("openhandsbot", "COMMENTED", "🔄 CHANGES REQUESTED")],
                  labels=["needs-host-tools", "openhands-review"]),
              "pending", "parked")
fail += check("needs-host-tools wins over success",
              run([rev("openhandsbot", "COMMENTED", "✅ APPROVED")],
                  labels=["Needs-Host-Tools"]),
              "pending", "parked")
fail += check("comma-separated PARK_LABEL honors both",
              run([rev("openhandsbot", "COMMENTED", "✅ APPROVED")], labels=["x"],
                  park="needs-human, needs-host-tools"),
              "success")
fail += check("other label no park",
              run([rev("openhandsbot", "COMMENTED", "✅ APPROVED")], labels=["openhands-review"]),
              "success")

print("\n-- park: deterministic round cap --")
# Realistic loop: each round the developer pushes a new head, so earlier verdicts
# sit on earlier heads and the newest review is on the current head.
h = [f"{c}" * 40 for c in "1234"]
four = [rev("openhandsbot", "COMMENTED", "r1\n\n🔄 CHANGES REQUESTED", cid=h[0], sub="2026-01-01T00:00:00Z"),
        rev("openhandsbot", "COMMENTED", "r2\n\n🔄 CHANGES REQUESTED", cid=h[1], sub="2026-01-02T00:00:00Z"),
        rev("openhandsbot", "COMMENTED", "r3\n\n🔄 CHANGES REQUESTED", cid=h[2], sub="2026-01-03T00:00:00Z"),
        rev("openhandsbot", "COMMENTED", "r4\n\n🔄 CHANGES REQUESTED", cid=h[3], sub="2026-01-04T00:00:00Z")]
fail += check("4th round -> parked", run(four, sha=h[3]), "pending", "parked")
fail += check("cap is env-driven", run(four, sha=h[3], max_rounds="9"), "failure")
fail += check("3rd round -> parked", run(four[:3], sha=h[2]), "pending", "parked")
fail += check("2 rounds -> failure", run(four[:2], sha=h[1]), "failure")
fail += check("same head re-reviewed twice", run([
    rev("openhandsbot", "COMMENTED", "r1\n\n🔄 CHANGES REQUESTED", cid=S, sub="2026-01-01T00:00:00Z"),
    rev("openhandsbot", "COMMENTED", "r2\n\n🔄 CHANGES REQUESTED", cid=S, sub="2026-01-02T00:00:00Z")]), "failure")
fail += check("approved head not counted", run([
    rev("openhandsbot", "COMMENTED", "a\n\n🔄 CHANGES REQUESTED", cid=h[0], sub="2026-01-01T00:00:00Z"),
    rev("openhandsbot", "COMMENTED", "a2\n\n✅ APPROVED", cid=h[0], sub="2026-01-02T00:00:00Z"),
    rev("openhandsbot", "COMMENTED", "b\n\n🔄 CHANGES REQUESTED", cid=h[1], sub="2026-01-03T00:00:00Z"),
    rev("openhandsbot", "COMMENTED", "c\n\n🔄 CHANGES REQUESTED", cid=h[2], sub="2026-01-04T00:00:00Z")], sha=h[2]), "failure")

print("\n-- fail closed --")
fail += check("reviews API 503", run([], boom="/reviews"), "pending", "could not decide")
fail += check("labels API 503", run([rev("openhandsbot", "COMMENTED", "✅ APPROVED")], boom="/labels"), "pending", "could not decide")


print("\n-- un-park: a human comment resets the round count --")
# Same 4 rounds, but a human spoke up after them: rounds are counted SINCE the
# last human comment, so this must NOT stay parked (otherwise the park is sticky
# forever and a maintainer can never get a fix built).
fail += check("human comment un-parks", run(four, sha=h[3],
              comments=[("jptrsn", "2026-02-01T00:00:00Z")]), "failure")
fail += check("bot comment does NOT reset", run(four, sha=h[3],
              comments=[("openhandsbot", "2026-02-01T00:00:00Z")]), "pending", "parked")
fail += check("comment between rounds", run(four, sha=h[3],
              comments=[("jptrsn", "2026-01-02T12:00:00Z")]), "failure")
fail += check("comments endpoint 503 fails closed", run(four, sha=h[3],
              boom="/comments"), "pending", "could not decide")

print("\n-- worker parity: the gate must never be more permissive than the worker --")
# The authority is the reviewer worker: main.py:764-770 strips ONLY the provenance
# line, then worker.py:453-466 does a plain endswith() with structured_reviews None
# (structured_publication is off in this deployment). If the gate ever publishes
# success for a body the worker would not adopt, the watchdog merges a PR that no
# reviewer verdict authorised. Being stricter is safe: it can only park a PR.
WORKER_PROVENANCE = re.compile(r"LLM profile: .* · Model: .*")


def worker_state(body):
    text = "\n".join(l for l in (body or "").splitlines()
                     if not WORKER_PROVENANCE.fullmatch(l.strip())).strip()
    for token, state in (("\u2705 APPROVED", "success"),
                         ("\U0001f504 CHANGES REQUESTED", "failure")):
        if text.endswith(token):
            return state
    if text.endswith("\U0001f6d1 MAINTAINER DECISION REQUIRED"):
        return "pending"
    return None


def gate_state(body):
    return gate_namespace()["verdict_of"](body)[0]


PARITY_BODIES = [
    "b\n\n\u2705 APPROVED",
    "b\n\n\u2705 APPROVED" + FOOTER,
    "b\n\n\u2705 APPROVED\n<!-- openhands-review-run: 7c1 -->",
    "b\n\n\u2705 APPROVED\n<!-- m -->\n\nLLM profile: `Q` \u00b7 Model: `m`",
    "b\n\n**\u2705 APPROVED**",
    "b\n\n\u2705 APPROVED\n```",
    "b\n\n> \u2705 APPROVED",
    "b\n\n\u2705 APPROVED   ",
    "b\n\n\U0001f504 CHANGES REQUESTED\n<!-- m -->",
    "b\n\n\U0001f6d1 MAINTAINER DECISION REQUIRED\n<!-- m -->",
    "b\n\n\u23f8 INCONCLUSIVE",
    "docs say to write:\n\n```\n\u2705 APPROVED\n```\ncannot approve, X is wrong",
    "b\n\nLGTM, please merge",
]
for index, body in enumerate(PARITY_BODIES):
    expected, got = worker_state(body), gate_state(body)
    if got == "success" and expected != "success":
        fail += 1
        print(f"  FAIL  body#{index} UNSAFE: worker={expected} gate=success")
    elif got != expected and not (expected is None and got == "pending"):
        fail += 1
        print(f"  FAIL  body#{index} unexplained: worker={expected} gate={got}")
    else:
        print(f"  PASS  body#{index:<2} worker={str(expected):8} gate={got}")

print("\n" + ("ALL PASS" if fail == 0 else f"{fail} FAILURES"))
sys.exit(1 if fail else 0)
