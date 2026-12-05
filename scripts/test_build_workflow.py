"""Shape test for .github/workflows/build-image.yaml (app-distribution U03).

Stdlib only, same discipline as scripts/test_factory_gate.py: this workflow is
never executed by CI (the repo's tests-only verification policy keeps docker and
compose work manual), so its frozen contract is pinned here by text. A dropped
fork guard, an unpinned action ref, a widened permission or a deleted version
guard is invisible to every other test in this repository and would ship
silently -- and each of those four is how a CI run pushes an image the manifest
does not describe, or pushes from a fork.

Parsing is line-oriented on purpose: PyYAML is not a backend dependency (absent
from the venv, and adding one for a CI-shape test is not allowed), and a `run:`
block's shell is as much part of the contract as the keys around it, which a YAML
parse would flatten into one opaque string.
"""
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "build-image.yaml"
CI = REPO_ROOT / ".github" / "workflows" / "ci.yaml"
CONFIG = REPO_ROOT / "app" / "config.yaml"

# Frozen pins: unit-03 frozen contract, intent F8 + D2.
OWNER_REPO = "jptrsn/sonduit"
GUARD = f"if: github.repository == '{OWNER_REPO}'"
INFO_SHA = "07f46fd2e19967768b5fd3000f91f857452b767c"
BUILDER_REF = "2026.09.0"
GHCR_PERMS = ("contents: read", "packages: write", "id-token: write")
JOBS = ("prepare", "prepare-matrix", "build", "manifest")

failures = []


def check(name, ok, detail=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {name:34} {detail}")
    if not ok:
        failures.append(name)


def strip_quotes(value):
    return value.strip().strip('"').strip("'")


def indent_of(line):
    return len(line) - len(line.lstrip(" "))


def code_only(text):
    """YAML comment lines removed — what 'must NOT contain' asserts on."""
    return "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))


def top_block(text, key):
    """The indented block under a column-0 `key:`, excluding the key line."""
    out = []
    inside = False
    for line in text.splitlines():
        if line.rstrip() == f"{key}:":
            inside = True
            continue
        if inside:
            if line and not line.startswith((" ", "#")):
                break
            out.append(line)
    return "\n".join(out)


def parse_jobs(text):
    """{job name: raw block}, split on the 2-space keys under `jobs:`."""
    jobs = {}
    current = None
    for line in top_block(text, "jobs").splitlines():
        if indent_of(line) == 2 and line.strip().endswith(":") and " " not in line.strip():
            current = line.strip()[:-1]
            jobs[current] = []
            continue
        if current is not None:
            jobs[current].append(line)
    return {name: "\n".join(lines) for name, lines in jobs.items()}


def job_field(block, key):
    """Value of a job-level (4-space) `key:`; None when absent."""
    match = re.search(rf"^    {re.escape(key)}:\s*(.*)$", block, re.M)
    return match.group(1).strip() if match else None


def job_permissions(block):
    """The `key: value` lines of a job's 4-space `permissions:` mapping."""
    lines = block.splitlines()
    try:
        start = next(i for i, l in enumerate(lines) if l.rstrip() == "    permissions:")
    except StopIteration:
        return []
    out = []
    for line in lines[start + 1:]:
        if not line.strip() or indent_of(line) <= 4:
            break
        out.append(line.split("#")[0].strip())
    return out


def needs_list(block):
    raw = (job_field(block, "needs") or "").strip()
    if raw.startswith("["):
        return [n.strip() for n in raw.strip("[]").split(",") if n.strip()]
    return [raw] if raw else []


def parse_steps(block):
    """Steps at the 6-space `- ` indent: name / id / uses plus their body."""
    raw_steps = []
    current = None
    for line in block.splitlines():
        if line.startswith("      - "):
            current = []
            raw_steps.append(current)
        if current is not None:
            current.append(line)
    steps = []
    for lines in raw_steps:
        body = "\n".join(lines)
        # The first field of a step sits on the `- ` line, the rest at 8 spaces.
        field = lambda k: (re.search(rf"^\s*(?:- )?{k}:\s*(.*)$", body, re.M)
                           or [None, None])[1]
        steps.append({
            "name": strip_quotes(field("name") or ""),
            "id": (field("id") or "").strip(),
            # A pinned `uses:` carries a trailing `# version` comment.
            "uses": (field("uses") or "").split(" #")[0].strip(),
            "body": body,
        })
    return steps


def with_map(step):
    """{key: value} for a step's `with:` mapping; a block scalar becomes a list."""
    return _map_for(step, "with")


def env_map(step):
    """{key: value} for a step's `env:` mapping (the safe route for ${{ }} values)."""
    return _map_for(step, "env")


def _map_for(step, key):
    lines = step["body"].splitlines()
    try:
        start = next(i for i, l in enumerate(lines) if l.strip() == f"{key}:")
    except StopIteration:
        return {}
    key_indent = indent_of(lines[start]) + 2
    out = {}
    i = start + 1
    while i < len(lines):
        line = lines[i]
        if not line.strip() or indent_of(line) < key_indent:
            break
        k, _, rest = line.strip().partition(":")
        rest = rest.strip()
        if rest.startswith("|"):
            block = []
            i += 1
            while i < len(lines) and (not lines[i].strip() or indent_of(lines[i]) > key_indent):
                if lines[i].strip():
                    block.append(lines[i].strip())
                i += 1
            out[k] = block
        else:
            out[k] = rest.split(" #")[0].strip()
            i += 1
    return out


def run_body(step):
    """The shell text of a step's `run:` block scalar ('' when it uses `with:`).

    Needed because a step body also carries `with:`/`env:` lines full of `${{ }}`,
    which are not shell text — an injection assertion must look at the script only.
    """
    lines = step["body"].splitlines()
    try:
        start = next(i for i, ln in enumerate(lines) if ln.strip().startswith("run:"))
    except StopIteration:
        return ""
    key_indent = indent_of(lines[start])
    out = []
    for line in lines[start + 1:]:
        if line.strip() and indent_of(line) <= key_indent:
            break
        out.append(line)
    return "\n".join(out)


def step_using(steps, pattern):
    return [s for s in steps if re.search(pattern, s["uses"])]


def step_named(steps, pattern):
    return [s for s in steps if re.search(pattern, s["name"], re.I)]


def value_of(step, key):
    got = with_map(step).get(key)
    return got if isinstance(got, str) else None


def list_of(step, key):
    got = with_map(step).get(key)
    return got if isinstance(got, list) else []


if not WORKFLOW.is_file():
    print(f"FAIL  {WORKFLOW.relative_to(REPO_ROOT)} does not exist — the workflow that "
          f"publishes ghcr.io/{OWNER_REPO} is missing entirely (unit-03 frozen contract)")
    sys.exit(1)

TEXT = WORKFLOW.read_text()
CODE = code_only(TEXT)
JOBS_MAP = parse_jobs(TEXT)

print("\n-- harness self-check: the parser must see a known-present thing --")
# AGENTS.md negative-result rule: an absence claim means nothing until the
# harness has shown it can see something that IS there.
check("workflow parses to the four frozen jobs",
      set(JOBS_MAP) == set(JOBS), f"got {sorted(JOBS_MAP)}")
all_uses = re.findall(r"^\s+uses:\s*(\S+)", CODE, re.M)
check("uses: refs are visible to the parser",
      len(all_uses) >= 6,
      f"{len(all_uses)} refs: {[u.split('@')[0].split('/')[-1] for u in all_uses]}")
CONFIG_VERSION = (re.search(r"^version:\s*[\"']?([^\"'\n#]+)[\"']?",
                            CONFIG.read_text(), re.M) or [None, None])[1]
CONFIG_IMAGE = (re.search(r"^image:\s*[\"']?([^\"'\n#]+)[\"']?",
                          CONFIG.read_text(), re.M) or [None, None])[1]
check("app/config.yaml is readable as the version source",
      bool(CONFIG_VERSION) and bool(CONFIG_IMAGE),
      f"version={CONFIG_VERSION} image={CONFIG_IMAGE}")
# The two shell expansions the contract pins are checked in Python against the
# same string the shell will see, so a pin on a wrong expansion cannot pass by
# the test agreeing with itself.
check("the pinned expansions yield ghcr.io/jptrsn + sonduit",
      CONFIG_IMAGE.rsplit("/", 1)[-1] == "sonduit"
      and CONFIG_IMAGE.rsplit("/", 1)[0] == "ghcr.io/jptrsn",
      f"{CONFIG_IMAGE} -> ${{image%/*}}=${CONFIG_IMAGE.rsplit('/', 1)[0]} "
      f"${{image##*/}}={CONFIG_IMAGE.rsplit('/', 1)[-1]}")

print("\n-- workflow identity and triggers --")
check("workflow name is 'Build image'",
      bool(re.search(r"^name:\s*[\"']?Build image[\"']?\s*$", CODE, re.M)),
      (re.search(r"^name:\s*(.*)$", CODE, re.M) or [None, "?"])[1])
on = top_block(TEXT, "on")
check("push trigger with v* tags",
      bool(re.search(r"^\s{2}push:\s*$", on, re.M))
      and bool(re.search(r"^\s+tags:\s*\[\s*['\"]?v\*['\"]?\s*\]", on, re.M)),
      " ".join(l.strip() for l in on.splitlines() if "tags" in l))
check("workflow_dispatch trigger",
      bool(re.search(r"^\s{2}workflow_dispatch:", on, re.M)),
      "a human can rebuild the config version without a tag (D2)")

print("\n-- the fork guard on every job --")
for job in JOBS:
    block = JOBS_MAP.get(job, "")
    check(f"{job}: repository guard", GUARD in block,
          "" if GUARD in block else "without it a fork's tag push builds and pushes")

print("\n-- prepare --")
prep = JOBS_MAP.get("prepare", "")
prep_steps = parse_steps(prep)
check("prepare: actions/checkout",
      bool(step_using(prep_steps, r"actions/checkout")),
      ", ".join(s["uses"] for s in prep_steps) or "no steps parsed")
info = step_using(prep_steps, r"home-assistant/actions/helpers/info")
check("prepare: helpers/info pinned to the frozen SHA",
      len(info) == 1 and info[0]["uses"] == f"home-assistant/actions/helpers/info@{INFO_SHA}",
      info[0]["uses"] if info else "helpers/info is not used")
check("prepare: helpers/info reads ./app",
      bool(info) and value_of(info[0], "path") == '"./app"',
      f"path={value_of(info[0], 'path') if info else None}")
for out in ("image", "version", "architectures", "name", "description", "url"):
    check(f"prepare: exports the {out} output",
          bool(re.search(rf"^      {out}:\s*\$\{{{{\s*steps\.\w+\.outputs\.{out}\s*\}}\}}\s*$",
                         prep, re.M)),
          "consumed by the matrix/build/manifest jobs")
check("prepare: derives image_name with ${image##*/}", "${image##*/}" in prep,
      "apps-example's derivation")
check("prepare: derives registry_prefix with ${image%/*}", "${image%/*}" in prep,
      "apps-example's derivation")
# Hardening: helpers/info's values are config-file strings (app/config.yaml
# name/description/image/url). Interpolated straight into a `run:` body, shell
# metacharacters in them execute in prepare (zizmor template-injection). They
# must arrive through `env:` (as the guard already does), so the script text
# stays free of `${{ ... }}` and `$(...)` stays data.
normalize_steps = step_named(prep_steps, r"Normalize app information")
normalize = normalize_steps[0] if normalize_steps else {"body": ""}
normalize_body = run_body(normalize)
_run_bodies = "\n".join(run_body(s) for s in prep_steps)
check("prepare: no ${{ }} interpolated into any run: shell text",
      "${{" not in _run_bodies,
      "inline ${{ }} in a run: body is shell injection over app/config.yaml; "
      "route the values through env:")
# Pin the safe route itself, not just the absence of the unsafe one: each of the
# five config-file values must be bound in env: to its helpers/info output and
# read back as a variable, so a helper that "fixes" the injection by deleting
# the env block (leaving the body reading unset vars) also goes red.
normalize_env = env_map(normalize)
for _key in ("image", "version", "name", "description", "url"):
    _var = f"INFO_{_key.upper()}"
    check(f"prepare: normalize binds {_key} in env: to steps.info.outputs.{_key}",
          _var in normalize_env and f"steps.info.outputs.{_key}" in normalize_env[_var]
          and re.search(rf"\b{_var}\b", normalize_body) is not None,
          f"env {list(normalize_env) or '(no env: block)'}")

print("\n-- version guard (D2: the tag must equal app/config.yaml version) --")
guard_steps = step_named(prep_steps, r"version guard|tag must match")
check("prepare: a version-guard step exists", len(guard_steps) == 1,
      f"steps: {[s['name'] for s in prep_steps]}")
guard = guard_steps[0]["body"] if guard_steps else ""
check("prepare: guard compares against the helpers/info version",
      "steps.info.outputs.version" in guard,
      "single source of truth is app/config.yaml, read through helpers/info")
check("prepare: guard strips the leading v from the tag",
      bool(re.search(r"\$\{[A-Za-z_][A-Za-z0-9_]*#v\}", guard)),
      "vX.Y.Z tag vs the config version")
check("prepare: guard fails with a readable message",
      "::error::" in guard and "app/config.yaml" in guard,
      "a mismatched tag must name the file and key to bump")
# A message that is printed and then swallowed is not a guard: the mismatched tag
# would still push. Pin the non-zero exit inside the mismatch branch (line-scoped,
# so the dispatch arm's `exit 0` cannot be mistaken for it).
mismatch_body = []
for i, line in enumerate(guard.splitlines()):
    if "!=" in line and "then" in line:
        for nxt in guard.splitlines()[i + 1:]:
            if nxt.strip().startswith("fi"):
                break
            mismatch_body.append(nxt)
        break
mismatch_body = "\n".join(mismatch_body)
check("prepare: guard exits non-zero on a mismatch",
      bool(mismatch_body) and "exit 1" in mismatch_body
      and "exit 0" not in mismatch_body,
      "a printed warning that exits 0 would still publish the mismatched tag")
check("prepare: guard keeps workflow_dispatch on the config version",
      "workflow_dispatch" in guard and "GITHUB_EVENT_NAME" in guard,
      "dispatch publishes the config version; no tag needed")
# Pin the dispatch arm as an early return, not just the presence of the two
# literals: a guard whose dispatch comparison target is renamed still contains
# both substrings but would fall through to the tag check and fail every manual
# run. Require the comparison line and its exit 0, line-scoped before the tag
# comparison (so the mismatch arm's exit 1 cannot satisfy it).
dispatch_ok = False
_gl = guard.splitlines()
for i, line in enumerate(_gl):
    if "GITHUB_EVENT_NAME" in line and re.search(r'=\s*"workflow_dispatch"', line):
        if any(re.search(r"\bexit 0\b", nxt) for nxt in _gl[i + 1:i + 4]):
            dispatch_ok = True
        break
check("prepare: guard returns 0 on the dispatch comparison, before the tag check",
      dispatch_ok,
      "workflow_dispatch must early-return (exit 0) keyed on GITHUB_EVENT_NAME")
guard_at = prep_steps.index(guard_steps[0]) if guard_steps else 99
consume_at = min([next((i for i, s in enumerate(prep_steps)
                        if re.search(p, s["name"], re.I)), 99)
                  for p in ("normalize", "build matrix")])
check("prepare: guard runs before the outputs are produced/consumed",
      guard_at < consume_at,
      f"order {[s['name'] for s in prep_steps]}")

print("\n-- prepare-matrix --")
pm = JOBS_MAP.get("prepare-matrix", "")
matrix = step_using(parse_steps(pm), r"prepare-multi-arch-matrix")
check("prepare-matrix: builder action at 2026.09.0",
      len(matrix) == 1
      and matrix[0]["uses"] == f"home-assistant/builder/actions/prepare-multi-arch-matrix@{BUILDER_REF}",
      matrix[0]["uses"] if matrix else "action is not used")
MATRIX_PAIRS = (("architectures", "architectures"),
                ("image-name", "image_name"),
                ("registry-prefix", "registry_prefix"))
if matrix:
    for key, want in MATRIX_PAIRS:
        got = value_of(matrix[0], key)
        check(f"prepare-matrix: {key} comes from prepare's {want}",
              bool(got) and f"needs.prepare.outputs.{want}" in got,
              f"{key}: {got or '(absent)'}")
else:
    for key, want in MATRIX_PAIRS:
        check(f"prepare-matrix: {key} comes from prepare's {want}", False,
              "the prepare-multi-arch-matrix step is missing")
check("prepare-matrix: exports the matrix for the build job",
      bool(re.search(r"^      build_matrix:\s*\$\{\{\s*steps\.\w+\.outputs\.matrix\s*\}\}\s*$",
                     pm, re.M)),
      "the build job's strategy reads it through needs")

print("\n-- build --")
build = JOBS_MAP.get("build", "")
build_steps = parse_steps(build)
check("build: needs prepare-matrix", "prepare-matrix" in needs_list(build),
      f"needs={needs_list(build)}")
# GitHub only resolves `needs.<job>.outputs.` for jobs declared in `needs:`, so a
# job that reads prepare's outputs must name prepare — silently empty otherwise,
# which would push `:latest` and a versionless image.
for consumer, block in (("build", build), ("manifest", JOBS_MAP.get("manifest", ""))):
    reads = set(re.findall(r"needs\.([\w-]+)\.outputs\.", block))
    declared = set(needs_list(block))
    check(f"{consumer}: declares every job whose outputs it reads",
          bool(reads) and reads <= declared,
          f"reads {sorted(reads)}, needs {sorted(declared)}")
check("build: matrix comes from the prepared matrix",
      bool(re.search(r"fromJSON\(needs\.prepare-matrix\.outputs\.build_matrix\)", build)),
      "per-arch image names are the builder's, not a hand-rolled list")
check("build: fail-fast is false",
      bool(re.search(r"^ {4,}fail-fast:\s*false\s*$", build, re.M)),
      "a dropped fail-fast lets an aarch64 failure hide an amd64 one")
check("build: runs on the matrix os",
      "matrix.os" in (job_field(build, "runs-on") or ""),
      f"runs-on={job_field(build, 'runs-on')} (the matrix carries the pinned runners)")
checkout = step_using(build_steps, r"actions/checkout")
check("build: checkout without git credentials",
      bool(checkout) and value_of(checkout[0], "persist-credentials") == "false",
      f"persist-credentials={value_of(checkout[0], 'persist-credentials') if checkout else None}")
bimg = step_using(build_steps, r"home-assistant/builder/actions/build-image")
check("build: build-image at 2026.09.0",
      len(bimg) == 1
      and bimg[0]["uses"] == f"home-assistant/builder/actions/build-image@{BUILDER_REF}",
      bimg[0]["uses"] if bimg else "action is not used")
BUILD_ASSERTIONS = (
    ("build: arch from the matrix", lambda b: value_of(b, "arch") == "${{ matrix.arch }}",
     lambda b: f"arch={value_of(b, 'arch')}"),
    ("build: context is the monorepo root",
     lambda b: strip_quotes(value_of(b, "context") or "") == ".",
     lambda b: f"context={value_of(b, 'context')} (the Dockerfile COPYs backend/ and frontend/)"),
    # The contract's word is `dockerfile:`; the action's input at 2026.09.0 is
    # `file` (actions/build-image/action.yml has no `dockerfile` key). GitHub
    # IGNORES an unknown `with:` input, and this action's fallback is
    # ${context}/Dockerfile -> ./Dockerfile, which does not exist here, so the
    # literal contract would build a nonexistent Dockerfile. Pinned to the name
    # that actually works — and red if someone "corrects" it back.
    ("build: Dockerfile is app/Dockerfile via the action's real input",
     lambda b: strip_quotes(value_of(b, "file") or "") == "app/Dockerfile"
     and value_of(b, "dockerfile") is None,
     lambda b: f"file={value_of(b, 'file')!r} dockerfile={value_of(b, 'dockerfile')!r}"),
    ("build: registry is ghcr.io",
     lambda b: strip_quotes(value_of(b, "container-registry") or "") == "ghcr.io",
     lambda b: f"container-registry={value_of(b, 'container-registry')}"),
    ("build: registry auth is secrets.GITHUB_TOKEN",
     lambda b: value_of(b, "container-registry-password") == "${{ secrets.GITHUB_TOKEN }}",
     lambda b: f"password={value_of(b, 'container-registry-password')} (no PAT, D2)"),
    ("build: image comes from the matrix",
     lambda b: value_of(b, "image") == "${{ matrix.image }}",
     lambda b: f"image={value_of(b, 'image')}"),
    ("build: push is enabled",
     lambda b: strip_quotes(value_of(b, "push") or "") == "true",
     lambda b: f"push={value_of(b, 'push')}"),
    ("build: version is the config version",
     lambda b: value_of(b, "version") == "${{ needs.prepare.outputs.version }}",
     lambda b: f"version={value_of(b, 'version')}"),
    ("build: image-tags are the config version + latest",
     lambda b: list_of(b, "image-tags") == ["${{ needs.prepare.outputs.version }}", "latest"],
     lambda b: f"tags={list_of(b, 'image-tags')}"),
)
if bimg:
    for name, predicate, detail in BUILD_ASSERTIONS:
        check(name, predicate(bimg[0]), detail(bimg[0]))
else:
    for name, _p, _d in BUILD_ASSERTIONS:
        check(name, False, "the build-image step is missing")
LABELS = ("io.hass.type=app", "io.hass.name=", "io.hass.description=", "io.hass.url=")
labels_joined = " ".join(list_of(bimg[0], "labels")) if bimg else ""
for label in LABELS:
    check(f"build: label {label.rstrip('=')}", label in labels_joined,
          "apps-example's label set; io.hass.url is conditional because "
          "app/config.yaml carries no url key")

print("\n-- manifest --")
man = JOBS_MAP.get("manifest", "")
pub = step_using(parse_steps(man), r"publish-multi-arch-manifest")
check("manifest: needs build", "build" in needs_list(man),
      f"needs={needs_list(man)} — a manifest over unbuilt images is a 404 parade")
check("manifest: publish-multi-arch-manifest at 2026.09.0",
      len(pub) == 1
      and pub[0]["uses"] == f"home-assistant/builder/actions/publish-multi-arch-manifest@{BUILDER_REF}",
      pub[0]["uses"] if pub else "action is not used")
MANIFEST_PAIRS = (("architectures", "architectures"),
                  ("image-name", "image_name"),
                  ("registry-prefix", "registry_prefix"))
MANIFEST_ASSERTIONS = (
    ("manifest: same tags as the build (version + latest)",
     lambda m: list_of(m, "image-tags") == ["${{ needs.prepare.outputs.version }}", "latest"],
     lambda m: f"tags={list_of(m, 'image-tags')}"),
    ("manifest: registry auth is secrets.GITHUB_TOKEN",
     lambda m: value_of(m, "container-registry-password") == "${{ secrets.GITHUB_TOKEN }}",
     lambda m: f"password={value_of(m, 'container-registry-password')} (no PAT, D2)"),
)
if pub:
    for key, want in MANIFEST_PAIRS:
        got = value_of(pub[0], key)
        check(f"manifest: {key} comes from prepare's {want}",
              bool(got) and f"needs.prepare.outputs.{want}" in got,
              f"{key}: {got or '(absent)'}")
    for name, predicate, detail in MANIFEST_ASSERTIONS:
        check(name, predicate(pub[0]), detail(pub[0]))
else:
    for key, want in MANIFEST_PAIRS:
        check(f"manifest: {key} comes from prepare's {want}", False,
              "the publish-multi-arch-manifest step is missing")
    for name, _p, _d in MANIFEST_ASSERTIONS:
        check(name, False, "the publish-multi-arch-manifest step is missing")

print("\n-- GHCR permissions (least privilege) --")
# The workflow-level default decides what prepare/prepare-matrix get without a
# job-level block; the header comment calls it "Least privilege overall", so pin
# it (write-all there is the ability for those jobs to publish to GHCR).
_tl = [ln.split("#")[0].strip() for ln in top_block(TEXT, "permissions").splitlines() if ln.strip()]
check("workflow-level permissions are contents: read only",
      _tl == ["contents: read"],
      f"got {_tl} — the default grants prepare/prepare-matrix whatever this says")
for job in ("build", "manifest"):
    perms = job_permissions(JOBS_MAP.get(job, ""))
    for perm in GHCR_PERMS:
        check(f"{job}: {perm}", perm in perms,
              "this job touches GHCR, so it needs exactly these three and no more")
    check(f"{job}: nothing beyond those three", set(perms) == set(GHCR_PERMS),
          f"got {perms}")
for job in ("prepare", "prepare-matrix"):
    perms = job_permissions(JOBS_MAP.get(job, ""))
    check(f"{job}: no packages/id-token grant",
          not any(p.startswith(("packages:", "id-token:")) for p in perms),
          f"least privilege: neither job touches the registry, got {perms}")
SECRETS_USED = sorted(set(re.findall(r"secrets\.([A-Za-z_][A-Za-z0-9_]*)", CODE)))
check("no secret other than GITHUB_TOKEN is referenced",
      set(SECRETS_USED) <= {"GITHUB_TOKEN"}, f"secrets used: {SECRETS_USED}")
check("builder refs are pinned, not floating on a branch",
      all(u.endswith(f"@{BUILDER_REF}") for u in all_uses
          if u.startswith("home-assistant/builder/")),
      "a floating ref lets the action that pushes our images change silently")
check("helpers/info is pinned to a commit, not a tag",
      all(u.endswith(f"@{INFO_SHA}") for u in all_uses if "helpers/info" in u),
      "its version output becomes the image tag")

print("\n-- CI wiring (the frozen 'one new step in CI / gates') --")
ci = CI.read_text()
check("CI / gates runs this script",
      bool(re.search(r"^\s*run: python3 scripts/test_build_workflow\.py$", ci, re.M)),
      "unwired, a regression in this shape is caught by nobody")
check("CI / gates runs it from the repo root",
      bool(re.search(r"working-directory: \.\n\s*run: python3 scripts/test_build_workflow\.py", ci)),
      "working-directory: . is the frozen step shape")
check("ci.yaml header says the build workflow exists",
      "build-image.yaml" in ci.split("on:")[0],
      "the header comment must stay truthful about tag runs")
check("ci.yaml job names are unchanged",
      all(re.search(rf"^  {job}:\s*$", ci, re.M)
          for job in ("factory-tests", "gates", "frontend", "e2e")),
      "required-check strings are '<workflow> / <job>'")
check("factory-tests needs-list is unchanged",
      bool(re.search(r"^\s*needs: \[gates, frontend, e2e\]$", ci, re.M)),
      "a dropped job silently shrinks what software-factory/tests claims to cover")

print("\n" + ("ALL PASS" if not failures else f"{len(failures)} FAILURES: {failures}"))
sys.exit(1 if failures else 0)
