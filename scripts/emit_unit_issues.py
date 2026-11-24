#!/usr/bin/env python3
"""Emit Software Factory issues from elaborated AI-DLC unit specs.

One issue per unit spec in .ai-dlc/<intent>/, labelled sonduit-unit and
left WITHOUT ready-for-dev: the triage gate applies that label one unit at
a time (serialization invariant). The spec files stay authoritative; the
issue is a pointer plus verbatim copies of the contract-bearing sections.

Stdlib only; issue creation shells out to the gh CLI.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

REPO_DEFAULT = "jptrsn/sonduit"
UNIT_RE = re.compile(r"^unit-\d{2}-[a-z0-9-]+\.md$")

BACKEND_GATES = """Backend trio:

```
cd backend && uv run pytest -q
cd backend && uv run ruff check .
cd backend && uv run ruff format --check .
```

If this unit changes backend surface the SPA consumes (API shapes, the
Ingress middleware, static serving), re-run the frontend quartet on the
final gate pass as untouched-code regressions."""

ALL_GATES = """All seven gates (backend trio + frontend quartet):

```
cd backend && uv run pytest -q
cd backend && uv run ruff check .
cd backend && uv run ruff format --check .
cd frontend && npm run test:unit
cd frontend && npm run lint
cd frontend && npm run build
cd frontend && npm run test:e2e
```"""


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Minimal YAML-subset parser for the unit-spec frontmatter keys."""
    if not text.startswith("---"):
        return {}, text
    end = text.index("\n---", 3)
    raw = text[3:end].splitlines()
    body = text[end + 4 :]
    fm: dict = {}
    key = None
    for line in raw:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$", line)
        if m:
            key, val = m.group(1), m.group(2).strip()
            if val == "":
                fm[key] = []
            elif val.startswith("[") and val.endswith("]"):
                fm[key] = [v.strip() for v in val[1:-1].split(",") if v.strip()]
            else:
                fm[key] = val.strip("'\"")
            if key == "depends_on" and fm[key] == []:
                key = None
        elif line.lstrip().startswith("- ") and key:
            fm[key].append(line.lstrip()[2:].strip().strip("'\""))
    return fm, body


def extract_section(body: str, heading: str) -> str | None:
    lines = body.splitlines()
    out: list[str] = []
    inside = False
    for line in lines:
        if line.strip() == f"## {heading}":
            inside = True
            continue
        if inside:
            if line.startswith("## "):
                break
            out.append(line)
    return "\n".join(out).strip() or None


def unit_subject(body: str, fallback: str) -> str:
    for line in body.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
            return re.sub(r"^Unit\s+\d+[:\s]+", "", title) or fallback
    return fallback


def load_units(intent_dir: Path) -> list[dict]:
    units = []
    for path in sorted(intent_dir.glob("unit-*.md")):
        if not UNIT_RE.match(path.name):
            continue
        text = path.read_text(encoding="utf-8")
        fm, body = parse_frontmatter(text)
        units.append(
            {
                "slug": path.name.removesuffix(".md"),
                "path": path,
                "fm": fm,
                "body": body,
                "subject": unit_subject(body, path.stem),
            }
        )
    return units


def gates_for(unit: dict) -> str:
    # discipline frontmatter only — the body mentions frontend/ in backend
    # units too (e.g. the static resolver); a backend unit that changes
    # SPA-facing surface gets the regression sentence inside BACKEND_GATES.
    if str(unit["fm"].get("discipline", "")).lower() == "frontend":
        return ALL_GATES
    return BACKEND_GATES


def build_body(intent: str, unit: dict, dep_slugs: list[str], dep_number: int | None) -> str:
    sections = []
    for heading in ("Frozen contract", "Scope", "Build steps"):
        sec = extract_section(unit["body"], heading)
        if sec:
            sections.append(f"## {heading}\n\n{sec}")
    criteria = extract_section(unit["body"], "Completion Criteria")
    if not criteria:
        raise SystemExit(
            f"{unit['path']}: no '## Completion Criteria' section — elaborate the "
            "spec before emitting; triage requires acceptance criteria in the body."
        )
    sections.append(f"## Acceptance criteria\n\n{criteria}")
    # Must begin literally "Depends on:" — github_client.dependencies_complete
    # parses `^Depends on:` (MULTILINE), so a bolded **Depends-on:** label reads
    # fine to a human and is invisible to the station enforcing the chain.
    if dep_number:
        dep_line = f"Depends on: #{dep_number} ({dep_slugs[0]})"
    elif dep_slugs:
        dep_line = f"Depends on: {dep_slugs[0]} (number assigned at emit time)"
    else:
        dep_line = "Depends on: none (first unit of the intent)"
    marker = f"<!-- sonduit-unit: {intent}/{unit['slug']} -->"
    return "\n\n".join(
        [
            f"**Intent spec:** `.ai-dlc/{intent}/intent.md`",
            f"**Unit spec:** `.ai-dlc/{intent}/{unit['slug']}.md`",
            f"**Discipline:** {unit['fm'].get('discipline', 'backend')}",
            dep_line,
            "This issue is a pointer. The spec files above are authoritative;\n"
            "on any mismatch with this body, stop and apply `needs-human` —\n"
            "do not resolve it locally.\n\n"
            "Load the `sonduit-issue-to-pr` skill before writing code.",
            "\n\n".join(sections),
            "## Verification policy\n\n"
            "Tests-only (pytest + TestClient + mocked MA/HA; vitest/Playwright for\n"
            "frontend units). Container checks (docker build / compose) and live\n"
            "HA/MA smoke are manual (human) work: list them under NOT VERIFIED,\n"
            "never mark them done. A phase report in `.agent/reports/` per the\n"
            "`sonduit-phase-report` skill is a PR requirement.\n\n"
            "## Gates\n\n" + gates_for(unit) + "\n\n" + marker,
        ]
    )


def existing_markers(repo: str, intent: str) -> set[str]:
    try:
        out = subprocess.run(
            [
                "gh",
                "issue",
                "list",
                "--repo",
                repo,
                "--state",
                "all",
                "--label",
                "sonduit-unit",
                "--search",
                f"{intent} in:title",
                "--json",
                "number,body",
                "--limit",
                "200",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
    except FileNotFoundError:
        print("gh CLI not found — use --dry-run or install gh", file=sys.stderr)
        raise SystemExit(2) from None
    found = set()
    for item in json.loads(out.stdout or "[]"):
        m = re.search(r"<!-- sonduit-unit: (.+?)/(.+?) -->", item.get("body") or "")
        if m:
            found.add(f"{m.group(1)}/{m.group(2)}")
    return found


def issue_map_path(intent_dir: Path) -> Path:
    return intent_dir / ".issue-map.json"


def load_map(intent_dir: Path) -> dict:
    p = issue_map_path(intent_dir)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def create_issue(repo: str, title: str, body: str) -> int:
    out = subprocess.run(
        [
            "gh",
            "issue",
            "create",
            "--repo",
            repo,
            "--title",
            title,
            "--body",
            body,
            "--label",
            "sonduit-unit",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    m = re.search(r"/issues/(\d+)", out.stdout)
    if not m:
        raise SystemExit(f"could not parse issue number from: {out.stdout!r}")
    return int(m.group(1))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--intent", required=True, help="intent slug under .ai-dlc/")
    ap.add_argument("--repo", default=REPO_DEFAULT)
    ap.add_argument("--dry-run", action="store_true", help="print bodies, create nothing")
    ap.add_argument(
        "--include-completed",
        action="store_true",
        help="also emit units whose spec status is completed/parked (warned)",
    )
    args = ap.parse_args()

    root = Path(__file__).resolve().parents[1]
    intent_dir = root / ".ai-dlc" / args.intent
    if not (intent_dir / "intent.md").exists():
        raise SystemExit(f"{intent_dir}/intent.md not found — elaborate the intent first")
    units = load_units(intent_dir)
    if not units:
        raise SystemExit(f"no unit specs found in {intent_dir}")

    mapping = load_map(intent_dir)
    known = set() if args.dry_run else existing_markers(args.repo, args.intent)

    for idx, unit in enumerate(units):
        status = str(unit["fm"].get("status", "pending"))
        if status in ("completed", "parked") and not args.include_completed:
            print(f"skip {unit['slug']} (status={status})")
            continue
        key = f"{args.intent}/{unit['slug']}"
        if key in known:
            print(f"skip {unit['slug']} (issue exists)")
            continue

        dep_slugs = unit["fm"].get("depends_on") or []
        if not dep_slugs and idx > 0:
            dep_slugs = [units[idx - 1]["slug"]]
        dep_number = mapping.get(dep_slugs[0]) if dep_slugs else None
        if dep_slugs and dep_number is None and not args.dry_run:
            missing = ", ".join(s for s in dep_slugs if s not in mapping)
            raise SystemExit(
                f"{unit['slug']}: Depends-on target not emitted yet ({missing}). "
                "Emit serially — do not backfill."
            )

        num = unit["slug"].split("-")[1]
        title = f"U{num} [{args.intent}]: {unit['subject']}"
        body = build_body(args.intent, unit, dep_slugs, dep_number)
        if args.dry_run:
            print(f"\n{'=' * 72}\nTITLE: {title}\n{'=' * 72}\n{body}\n")
            continue
        number = create_issue(args.repo, title, body)
        mapping[unit["slug"]] = number
        issue_map_path(intent_dir).write_text(
            json.dumps(mapping, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        print(f"created #{number}: {title}")

    if args.dry_run:
        print("\n(dry run — nothing created)")


if __name__ == "__main__":
    main()
