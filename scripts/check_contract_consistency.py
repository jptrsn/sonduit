#!/usr/bin/env python3
"""Report when the authoritative documents state one contract in two ways.

Three defects parked #42, all the same shape: two authoritative documents
described one contract differently and nothing compared them. "The spec files
are authoritative" cannot settle that -- both sides were authoritative.

Advisory by default. Deliberate: calibrated on this repo's own specs, a stricter
corpus-wide rule produced 21 findings on a clean develop (single-mention DB and
HA column names are legitimate). A check that cries wolf gets ignored, which is
worse than no check. `--strict` turns findings into a failing exit for humans
who want to triage them.

Enforcement is the two role skills, not CI: `sonduit-issue-to-pr` requires a unit
run before implementing and `sonduit-reviewer` makes an undeclared finding major.
The backend gates (`cd backend && uv run ruff check .`) are backend-scoped and do
not reach this file, so a finding stays visible only if the agent obeys the skill
-- which is why the reviewer side, not just the author side, is wired.

Checks
  A  corroboration  a response-shape field named in a `gains`/shape sentence
                    that occurs in exactly ONE file repo-wide is drift:
                    `items_selected` occurs once while every genuine wire token
                    (`selected_bytes`, `total_bytes`, `max_bytes`, `mtime_disk`)
                    occurs in 2+.
  B  bare-type     a sentence annotating some wire fields' types leaves a
                    sibling unannotated (`mtime_disk` -- int or str on the wire?).
  C  frozen-update a unit spec that extends something the invariants freeze must
                    name the invariant it amends; otherwise the invariant text
                    silently goes stale and the next build stops on a phantom
                    conflict (what happened to invariant 34).

Stdlib only. From the repo root:
  python3 scripts/check_contract_consistency.py [--strict] [--unit PATH]
Regression cover: scripts/test_contract_consistency.py (stdlib, like
test_factory_gate.py).
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

SPEC_DIRS = (".ai-dlc", ".agent")
# Reports are historical evidence (AGENTS.md:36): they quote the contract as it
# stood when written and must stay falsifiable, so they are never compared.
EXCLUDE = re.compile(r"(^|/)(reports|node_modules|\.git)(/|$)|CHANGELOG")
# Prose ABOUT the specs must not corroborate a field name: a skill that cites
# `items_selected` as its worked example would otherwise make the drift it
# documents look corroborated. Only contracts and code count.
NON_CONTRACT = re.compile(r"\.agents/skills/|^docs/|(^|/)README\.md$")
SHAPE_CTX = re.compile(r"\bgains?\b|manifest|frozen contract|response shape", re.I)
BACKTICK = re.compile(r"`([a-z][a-z0-9_]{3,})`")
# The paren must actually state a TYPE, otherwise "`set_starred` (next to ...)"
# reads as an annotation and every prose paren becomes a finding.
TYPED = re.compile(r"`([a-z][a-z0-9_]{3,})`\s*\(\s*(?:int|str|bool|float|bytes|"
                   r"datetime|ISO|hex|Σ|sum|\d+\s*hex)", re.I)
NOT_A_FIELD = re.compile(r"^(?:set_|get_|_ |app/|test_)|\.(?:py|md|yaml|json)$|"
                         r"^filesystem_|^webdav$|_api$|_impl$")
FROZEN_UPDATE = re.compile(r"version.{0,40}(EXTENDS|frozen update)", re.I | re.S)
INVARIANT_CITE = re.compile(r"invariant\s+\d+", re.I)
# A field name is a wire field only if it shares a whole-word stem with a token
# corroborated elsewhere -- that is what separates `items_selected` (variant of the
# corroborated `selected_bytes`) from `album_dir` (a legitimate one-off column).
def stems(name: str) -> set[str]:
    return {s for s in name.split("_") if len(s) > 3}


def docs() -> list[Path]:
    out: list[Path] = []
    for d in SPEC_DIRS:
        root = Path(d)
        if root.is_dir():
            out += [p for p in root.rglob("*.md") if not EXCLUDE.search(str(p))]
    return sorted(set(out))


def file_counts(terms: set[str]) -> dict[str, int]:
    """How many tracked files mention each term, from one git grep per term."""
    counts: dict[str, int] = {}
    for t in sorted(terms):
        r = subprocess.run(["git", "grep", "-l", "-F", t, "--"],
                           capture_output=True, text=True)
        counts[t] = len([f for f in r.stdout.split()
                         if not EXCLUDE.search(f) and not NON_CONTRACT.search(f)])
    return counts


def sentences(text: str) -> list[str]:
    """Fold markdown line-wrapping first: these specs hard-wrap mid-sentence, and
    splitting on raw newlines separates a field from the sentence that types it."""
    folded = " ".join(" ".join(b.split()) for b in re.split(r"\n\s*\n", text))
    return [s.strip() for s in re.split(r"(?<=[.;])\s+", folded) if s.strip()]


def paragraphs(text: str) -> list[str]:
    """A's scope. The specs put the shape context ("D3 — ... manifest. Shape: ...")
    in a heading sentence and the field list sentences later, so A must judge a
    whole paragraph; B must stay sentence-tight or it drowns in prose parens."""
    return [" ".join(b.split()) for b in re.split(r"\n\s*\n", text) if b.strip()]


def introduced(text: str) -> set[str]:
    """Names a spec *defines* rather than merely references. A unit spec is
    supposed to introduce new API surface (`resolve_disk_path`, a new error
    reason), and it will be single-source until the code lands. Drift is a
    field VALUE named once beside a corroborated sibling, so definitions are
    out of scope for A."""
    out = set()
    for block in re.findall(r"```(?:python|py|json|sql)?\n(.*?)```", text, re.S):
        out |= set(re.findall(r"\b([a-z][a-z0-9_]{3,})\b", block))
    out |= set(re.findall(r"\b(?:def|class)\s+([A-Za-z_][A-Za-z0-9_]{3,})", text))
    return out


def check_corroboration(paths: list[Path]) -> list[str]:
    """A: a wire field must be corroborated beyond the single place that names it."""
    shape_terms: dict[str, set[str]] = defaultdict(set)
    defined: set[str] = set()
    for p in paths:
        body = p.read_text(encoding="utf-8")
        defined |= introduced(body)
        for para in paragraphs(body):
            if SHAPE_CTX.search(para):
                for t in BACKTICK.findall(para):
                    shape_terms[t].add(p)
    if not shape_terms:
        return []
    counts = file_counts(set(shape_terms))
    # Only judge a lone name against a sibling it literally sits next to, which is
    # what makes `items_selected` (beside corroborated `selected_bytes`, sharing the
    # stem "selected") a finding while a single-mention DB/HA column is not.
    neighbours: dict[str, set[str]] = defaultdict(set)
    for p in paths:
        for para in paragraphs(p.read_text(encoding="utf-8")):
            if not SHAPE_CTX.search(para):
                continue
            found = BACKTICK.findall(para)
            for t in found:
                for o in found:
                    if o != t:
                        neighbours[t] |= (stems(o) if counts.get(o, 0) >= 2 else set())
    out = []
    for t, n in sorted(counts.items()):
        if n != 1 or t in defined or not (stems(t) & neighbours.get(t, set())):
            continue
        where = sorted(map(str, shape_terms[t]))[0]
        out.append(f"A corroboration: `{t}` names a response/shape field but occurs "
                   f"in exactly one file ({where}) while sitting beside a corroborated "
                   f"sibling sharing its stem -- check it against the sibling fields "
                   f"declared in the same shape, or drop it")
    return out


def check_bare_types(paths: list[Path]) -> list[str]:
    """B: within one field-enumerating sentence, no wire field may be untyped."""
    out = []
    for p in paths:
        for sent in sentences(p.read_text(encoding="utf-8")):
            if not SHAPE_CTX.search(sent):
                continue
            typed = set(TYPED.findall(sent))
            if not typed:
                continue
            bare = [b for b in BACKTICK.findall(sent)
                    if b not in typed and "_" in b and not NOT_A_FIELD.search(b)]
            if bare:
                out.append(f"B bare-type: {p} annotates {sorted(typed)} but leaves "
                           f"{sorted(set(bare))} unannotated in \"{sent[:64]}...\" -- pin the "
                           f"Python and JSON type, and say whether absent means null or "
                           f"key-omitted")
    return out


def check_frozen_updates(paths: list[Path]) -> list[str]:
    """C: a spec that extends a frozen surface must name the invariant it amends."""
    out = []
    for p in paths:
        if "/unit-" not in str(p):
            continue
        body = p.read_text(encoding="utf-8")
        for m in FROZEN_UPDATE.finditer(body):
            window = body[max(0, m.start() - 300): m.end() + 500]
            if not INVARIANT_CITE.search(window):
                out.append(f"C frozen-update: {p} extends a surface the invariants freeze "
                           f"(\"{' '.join(m.group(0).split())[:48]}\") without naming the "
                           f"invariant it amends -- amend the invariant in the same change, "
                           f"or the stale text makes the next build stop on a phantom conflict")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strict", action="store_true",
                    help="exit non-zero on findings (for humans triaging; CI stays advisory)")
    ap.add_argument("--unit", help="restrict to one unit spec path")
    args = ap.parse_args()
    if not Path(".ai-dlc").is_dir():
        print("run from the repo root", file=sys.stderr)
        return 2
    # Corroboration and typing are judged against the WHOLE corpus (that is the
    # point: a field corroborated nowhere else is the finding), while the
    # frozen-update check is scoped to the unit being built.
    corpus = docs()
    scoped = [Path(args.unit)] if args.unit else corpus
    findings = (check_corroboration(corpus) + check_bare_types(corpus)
                + check_frozen_updates(scoped))
    for f in findings:
        print(f"{'FAIL' if args.strict else 'WARN'} {f}")
    print(f"{'FAIL' if findings and args.strict else 'PASS'}: {len(findings)} "
          f"contract-consistency finding(s) across {len(corpus)} spec documents")
    return 1 if (findings and args.strict) else 0


if __name__ == "__main__":
    sys.exit(main())
