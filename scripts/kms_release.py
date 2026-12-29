#!/usr/bin/env python3
"""Prepare and check Noggin releases. Standard library only (see docs/releases.md).

    python3 scripts/kms_release.py next               # the version the next release gets
    python3 scripts/kms_release.py prepare [VERSION]  # close Unreleased into a release, set the version
    python3 scripts/kms_release.py notes VERSION      # print that release's changelog (release notes)
    python3 scripts/kms_release.py check [--tag vX]   # version files agree (and match the tag)
    python3 scripts/kms_release.py current            # the version in the code now

Versions are YEAR.MONTH.PATCH: the release made in January 2027 is 2027.1.0, and a fix
released after it in the same month is 2027.1.1. Tags are the version with a v: v2027.1.0.

`prepare` moves everything under "## [Unreleased]" in CHANGELOG.md into
"## [VERSION] - DATE", leaves an empty Unreleased section on top, and writes VERSION into
backend/app/core/version.py, dashboard/package.json and dashboard/package-lock.json.
Merging that change into main is what releases it: .github/workflows/release.yml tags it,
builds the images and publishes the GitHub release.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = ROOT / "CHANGELOG.md"
BACKEND_VERSION = ROOT / "backend" / "app" / "core" / "version.py"
PACKAGE = ROOT / "dashboard" / "package.json"
LOCK = ROOT / "dashboard" / "package-lock.json"

VERSION_RE = re.compile(r"^(\d{4})\.(\d{1,2})\.(\d+)$")
HEADING_RE = re.compile(r"^## \[([^\]]+)\](.*)$", re.M)


def fail(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(1)


# --- reading -------------------------------------------------------------------------------

def current() -> str:
    m = re.search(r'^VERSION = "([^"]+)"', BACKEND_VERSION.read_text(), re.M)
    if not m:
        fail(f"no VERSION = \"...\" line in {BACKEND_VERSION.relative_to(ROOT)}")
    return m.group(1)


def sections(text: str) -> list[tuple[str, int, int]]:
    """(name, start of heading, end of section) for each "## [name]" in the changelog."""
    found = list(HEADING_RE.finditer(text))
    out = []
    for i, m in enumerate(found):
        end = found[i + 1].start() if i + 1 < len(found) else _links_start(text, m.end())
        out.append((m.group(1), m.start(), end))
    return out


def _links_start(text: str, after: int) -> int:
    """Where the link references at the bottom ("[1.0]: https://...") begin, or the end."""
    m = re.search(r"^\[[^\]]+\]: \S+\s*$", text[after:], re.M)
    return after + m.start() if m else len(text)


def section_body(text: str, name: str) -> str | None:
    for n, start, end in sections(text):
        if n.lower() == name.lower():
            body = text[start:end]
            return body.split("\n", 1)[1].strip("\n") if "\n" in body else ""
    return None


def released_versions(text: str) -> list[str]:
    return [n for n, _, _ in sections(text) if VERSION_RE.match(n)]


def next_version(today: dt.date | None = None) -> str:
    today = today or dt.date.today()
    text = CHANGELOG.read_text()
    patches = [int(VERSION_RE.match(v).group(3)) for v in released_versions(text)
               if VERSION_RE.match(v).group(1, 2) == (str(today.year), str(today.month))]
    return f"{today.year}.{today.month}.{max(patches) + 1 if patches else 0}"


# --- commands ------------------------------------------------------------------------------

def cmd_next(_args) -> None:
    print(next_version())


def cmd_current(_args) -> None:
    print(current())


def cmd_notes(args) -> None:
    version = args.version.removeprefix("v")
    body = section_body(CHANGELOG.read_text(), version)
    if body is None:
        fail(f"CHANGELOG.md has no section for {version}")
    print(body.strip())


def cmd_prepare(args) -> None:
    version = (args.version or next_version()).removeprefix("v")
    if not VERSION_RE.match(version):
        fail(f"{version} isn't YEAR.MONTH.PATCH, like 2027.1.0")
    text = CHANGELOG.read_text()
    if version in released_versions(text):
        fail(f"CHANGELOG.md already has a section for {version}")
    unreleased = section_body(text, "Unreleased")
    if unreleased is None:
        fail("CHANGELOG.md has no ## [Unreleased] section")
    if not re.search(r"^- ", unreleased, re.M):
        fail("nothing under Unreleased to release")

    date = (args.date or dt.date.today().isoformat())
    m = HEADING_RE.search(text)  # the first section is Unreleased
    if m.group(1).lower() != "unreleased":
        fail("## [Unreleased] must be the first section of CHANGELOG.md")
    new_heading = f"## [Unreleased]\n\n## [{version}] - {date}\n"
    text = text[:m.start()] + new_heading + text[m.end() + 1:]
    text = _update_links(text, version)
    CHANGELOG.write_text(text)
    set_version(version)
    print(f"Prepared {version}: CHANGELOG.md, {BACKEND_VERSION.relative_to(ROOT)}, dashboard/package.json")
    print("Next: write '### Before you update' if anything needs the owner's action, sweep the docs,")
    print("run the checks and open a pull request (docs/releases.md, 'Making a release').")


def _update_links(text: str, version: str) -> str:
    """Keep the compare links at the bottom current, if the changelog has them."""
    m = re.search(r"^\[Unreleased\]: (https://github\.com/[^/\s]+/[^/\s]+)/compare/(\S+)\.\.\.HEAD\s*$", text, re.M)
    if not m:
        return text
    repo, prev = m.group(1), m.group(2)
    lines = (f"[Unreleased]: {repo}/compare/v{version}...HEAD\n"
             f"[{version}]: {repo}/compare/{prev}...v{version}\n")
    return text[:m.start()] + lines + text[m.end():].lstrip("\n")


def set_version(version: str) -> None:
    s = BACKEND_VERSION.read_text()
    BACKEND_VERSION.write_text(re.sub(r'^VERSION = "[^"]*"', f'VERSION = "{version}"', s, count=1, flags=re.M))
    for path in (PACKAGE, LOCK):
        if not path.exists():
            continue
        data = json.loads(path.read_text())
        data["version"] = version
        if path == LOCK and "" in data.get("packages", {}):
            data["packages"][""]["version"] = version
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def cmd_check(args) -> None:
    problems = []
    version = current()
    pkg = json.loads(PACKAGE.read_text()).get("version")
    if pkg != version:
        problems.append(f"dashboard/package.json says {pkg}, backend/app/core/version.py says {version}")
    if LOCK.exists():
        lock = json.loads(LOCK.read_text())
        if lock.get("version") != version or lock.get("packages", {}).get("", {}).get("version") != version:
            problems.append(f"dashboard/package-lock.json doesn't say {version} (run: cd dashboard && npm install)")
    text = CHANGELOG.read_text()
    if section_body(text, "Unreleased") is None:
        problems.append("CHANGELOG.md has no ## [Unreleased] section")
    if VERSION_RE.match(version) and section_body(text, version) is None:
        problems.append(f"CHANGELOG.md has no section for {version}")
    if args.tag and args.tag.removeprefix("v") != version:
        problems.append(f"tag {args.tag} doesn't match the version in the code, {version}")
    for p in problems:
        print(f"- {p}")
    if problems:
        sys.exit(1)
    print(f"ok: {version}")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("next", help="the version the next release gets").set_defaults(fn=cmd_next)
    sub.add_parser("current", help="the version in the code now").set_defaults(fn=cmd_current)
    p = sub.add_parser("prepare", help="close Unreleased into a release and set the version")
    p.add_argument("version", nargs="?")
    p.add_argument("--date", help="release date, YYYY-MM-DD (default today)")
    p.set_defaults(fn=cmd_prepare)
    p = sub.add_parser("notes", help="print a release's changelog section")
    p.add_argument("version")
    p.set_defaults(fn=cmd_notes)
    p = sub.add_parser("check", help="version files agree with each other and the changelog")
    p.add_argument("--tag")
    p.set_defaults(fn=cmd_check)
    args = ap.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
