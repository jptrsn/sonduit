#!/usr/bin/env python3
"""Decision matrix for scripts/check_contract_consistency.py.

Stdlib only, like test_factory_gate.py: each check runs on fixture corpora that
reproduce the three #42 defects verbatim, so the detection the skills now
depend on cannot silently regress — a drift check that stops firing is worse
than none, because the skills tell the agent the findings are already filtered.
The real corpus is smoke-run only; its findings are maintainer triage input,
not assertions, so fixing a spec never breaks this test.
"""
import re
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_contract_consistency as ccc

fail = 0


def expect(name, findings, want, absent=False):
    """want=None asserts total silence; absent=True asserts no finding mentions
    `want` while other findings may legitimately fire in the same fixture."""
    global fail
    if absent:
        ok = not any(want in f for f in findings)
        detail = f"ignored {want}" if ok else f"UNEXPECTEDLY FLAGGED {want}"
    elif want is None:
        ok = not findings
        detail = "silent" if ok else f"UNEXPECTED {findings[0][:70]}"
    else:
        ok = any(want in f for f in findings)
        detail = f"caught {want}" if ok else f"MISSING {want}"
    print(f"  {'PASS' if ok else 'FAIL'}  {name:58} {detail}")
    if not ok:
        fail += 1


def corpus(files: dict[str, str]):
    """Write a fixture corpus and run A+B over it. `git grep` is stubbed to the
    fixture only, so corroboration is judged inside the fixture, not the repo."""
    root = Path("/tmp/ccc-fixture")
    for p in root.rglob("*"):
        if p.is_file():
            p.unlink()
    for rel, body in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(body, encoding="utf-8")
    real_run = ccc.subprocess.run

    def fake_run(cmd, **kw):
        term = cmd[4]
        hits = [str(p.relative_to(root)) for p in sorted(root.rglob("*"))
                if p.is_file() and term in p.read_text(encoding="utf-8")]
        return types.SimpleNamespace(stdout="\n".join(hits))
    ccc.subprocess.run = fake_run
    try:
        paths = [root / rel for rel in files]
        return ccc.check_corroboration(paths), ccc.check_bare_types(paths)
    finally:
        ccc.subprocess.run = real_run


# ---- the real #42 texts (unit-04:56-61 and intent.md:285), trimmed to shape ----
D3_SHAPE = ("**D3 — stateless versioned manifest.** Shape: `{playlist_id, name, "
            "items: [{track_id, sync, mtime, size?, sha256?}], total_bytes?}`. "
            "Budget: `max_bytes` selects a deterministic prefix in playlist "
            "position order (`items_selected`, `selected_bytes`); no budget = "
            "all eligible items.")
U4_MANIFEST = ("- Manifest integration (`manifest.py`): with the option set, eligible "
               "items gain `size` (int), `sha256` (str, 64 hex), `total_bytes` (Σ over "
               "`sync: true` items), and `mtime_disk` ONLY when `int(details) != stat "
               "st_mtime`; `max_bytes` now valid: deterministic prefix in playlist "
               "position order over `sync: true` items (`items` gains `selected: bool`, "
               "plus `selected_bytes`).")
CORROBORATION = {"intent.md": D3_SHAPE,
                 "unit-04-file-meta.md": U4_MANIFEST}

# ---- A: corroboration ----
a, _ = corpus(CORROBORATION)
expect("A fires on the real items_selected parenthetical", a, "items_selected")
a, _ = corpus({"intent.md": D3_SHAPE.replace("`items_selected`, ", ""),
               "unit-04-file-meta.md": U4_MANIFEST})
expect("A silent once the drift token is removed", a, None)
a, _ = corpus({**CORROBORATION, "docs/explainer.md":
               "`items_selected` is the deprecated alias; do not use it."})
expect("A not fooled by docs ABOUT the spec citing the name", a, "items_selected")
a, _ = corpus({"intent.md": D3_SHAPE, "unit-04-file-meta.md": U4_MANIFEST,
               "unit-07-new-api.md": "The manifest gains `sync_cursor`, defined:\n"
                                     "```python\nsync_cursor: int\n```"})
expect("A ignores a name the spec introduces in a code block", a, "sync_cursor",
       absent=True)
a, _ = corpus({"intent.md": "The manifest carries `album_dir` and "
               "`selected_bytes` (int) side by side."})
expect("A ignores a legitimate single-mention column", a, "album_dir", absent=True)

# ---- B: bare types ----
_, b = corpus(CORROBORATION)
expect("B fires on the real mtime_disk sentence", b, "mtime_disk")
_, b = corpus({"unit-x.md": U4_MANIFEST.replace("`mtime_disk` ONLY",
                                                "`mtime_disk` (int) ONLY")})
expect("B silent once mtime_disk is typed", b, None)
_, b = corpus({"unit-y.md": "`app/db/repositories.py` gains `set_starred` (next to "
               "`set_user_rating`) and `play_count` (int)."})
expect("B ignores prose parens and setter names", b, None)
_, b = corpus({"unit-z.md": "The manifest\n  gains `size` (int), `sha256` (str, 64 hex), "
               "and\n  `mtime_disk` when stale."})
expect("B still fires across hard-wrapped lines", b, "mtime_disk")

# ---- C: frozen update without an invariant citation ----
UNIT_C = ("## Frozen contract\n- `version` EXTENDS (frozen update): the per-member "
          "term becomes five.\n")
UNIT_C_OK = UNIT_C + "Amends invariant 34 in the same change.\n"
for name, body, want in (("C fires when the invariant is not named", UNIT_C,
                          "frozen-update"),
                         ("C silent when the unit cites the invariant", UNIT_C_OK,
                          None)):
    p = Path("/tmp/ccc-unit/unit-04-file-meta.md")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body, encoding="utf-8")
    expect(name, ccc.check_frozen_updates([p]), want)

# ---- wiring contracts (text assertions, house style) ----
dev = Path(".agents/skills/sonduit-issue-to-pr/SKILL.md").read_text(encoding="utf-8")
rev = Path(".agents/skills/sonduit-reviewer/SKILL.md").read_text(encoding="utf-8")
for required, where in (("scripts/check_contract_consistency.py", "developer skill"),
                        ("DEVIATIONS", "developer skill"),
                        ("scripts/check_contract_consistency.py", "reviewer skill")):
    ok = required in (dev if where == "developer skill" else rev)
    print(f"  {'PASS' if ok else 'FAIL'}  {where} still references {required!r}")
    fail += 0 if ok else 1
nums = [int(m) for m in re.findall(r"^(\d+)\. ", rev.split("## Review process")[1], re.M)]
ok = nums == list(range(1, len(nums) + 1))
print(f"  {'PASS' if ok else 'FAIL'}  reviewer process stays numbered 1..{len(nums)} "
      f"(found {nums})")
fail += 0 if ok else 1

# ---- real-corpus smoke: must run clean of crashes, exit 0 or 1 ----
sys.argv = ["x"]
code = ccc.main()
ok = code in (0, 1)
print(f"  {'PASS' if ok else 'FAIL'}  real corpus runs advisory (exit {code})")
fail += 0 if ok else 1

print("\n" + ("ALL PASS" if fail == 0 else f"{fail} FAILURES"))
sys.exit(1 if fail else 0)
