#!/usr/bin/env python3
"""Validate entry formatting, SPDX licenses, tags, and kudos blocks in division lists."""

from __future__ import annotations

import re
import sys
from pathlib import Path

try:
    from license_expression import get_spdx_licensing
except ImportError:  # pragma: no cover - fallback when run outside CI venv
    get_spdx_licensing = None

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRIBUTING_PATH = REPO_ROOT / "CONTRIBUTING.md"
DIVISION_FILES = [
    REPO_ROOT / "awesome-introductory.md",
    REPO_ROOT / "awesome-autonomous.md",
]

SPECIAL_LICENSES = {"Unlicensed", "Proprietary"}

ENTRY_RE = re.compile(
    r"^[-*]\s+\*\*\[([^\]]+)\]\((https?://[^\s)]+)\)\*\*\s+—\s+(.+?)\s+"
    r"\(`([^`]+)`\s+·\s+by\s+(.+?)\s+·\s+((?:`[a-z0-9-]+`\s*)+)\)$"
)
TAG_RE = re.compile(r"`([a-z0-9-]+)`")
DETAILS_OPEN_RE = re.compile(r"^\s*<details>\s*<summary>Used by (\d+) teams?</summary>\s*$")
DETAILS_CLOSE_RE = re.compile(r"^\s*</details>\s*$")
CITATION_BULLET_RE = re.compile(r"^\s+[-*]\s+.+$")


def load_allowed_tags(contributing_path: Path) -> set[str]:
    """Parse allowed tags from the '## Allowed Tags' section of CONTRIBUTING.md."""
    text = contributing_path.read_text(encoding="utf-8")
    in_section = False
    tags: set[str] = set()

    for line in text.splitlines():
        if line.startswith("## Allowed Tags"):
            in_section = True
            continue
        if in_section and line.startswith("## "):
            break
        if in_section and line.lstrip().startswith(("* ", "- ")):
            tags.update(TAG_RE.findall(line))

    if not tags:
        raise RuntimeError(f"No allowed tags found in {contributing_path}")
    return tags


def validate_license(license_id: str, licensing: object | None) -> str | None:
    """Return an error message if license_id is invalid, otherwise None."""
    if license_id in SPECIAL_LICENSES:
        return None
    if licensing is None:
        return "license-expression package not installed; cannot validate SPDX ID"

    info = licensing.validate(license_id)  # type: ignore[attr-defined]
    if info.errors:
        return f"invalid SPDX license '{license_id}': {'; '.join(info.errors)}"
    return None


def validate_file(path: Path, allowed_tags: set[str], licensing: object | None) -> list[str]:
    """Validate all entries and kudos blocks in a division Markdown file."""
    errors: list[str] = []
    lines = path.read_text(encoding="utf-8").splitlines()
    rel = path.relative_to(REPO_ROOT)

    in_entries = False
    current_category = ""
    prev_name: str | None = None
    i = 0

    while i < len(lines):
        line = lines[i]
        lineno = i + 1

        if line.strip() == "---":
            in_entries = True
            i += 1
            continue

        if not in_entries:
            i += 1
            continue

        if line.startswith("## "):
            current_category = line[3:].strip()
            prev_name = None
            i += 1
            continue

        stripped = line.strip()
        if not stripped or stripped.startswith("<!--"):
            i += 1
            continue

        if line.startswith(("* ", "- ")):
            match = ENTRY_RE.match(line)
            if not match:
                errors.append(
                    f"{rel}:{lineno}: entry does not match expected format: "
                    "`- **[Name](url)** — Description. (`SPDX` · by Contributor · `tag1`)`"
                )
                i += 1
                continue

            name, _url, _desc, license_id, _contributor, tags_raw = match.groups()

            if prev_name is not None and name.lower() < prev_name.lower():
                errors.append(
                    f"{rel}:{lineno}: '{name}' is out of alphabetical order "
                    f"after '{prev_name}' in '{current_category}'"
                )
            prev_name = name

            lic_err = validate_license(license_id, licensing)
            if lic_err:
                errors.append(f"{rel}:{lineno}: {lic_err}")

            tags = TAG_RE.findall(tags_raw)
            if not (1 <= len(tags) <= 4):
                errors.append(f"{rel}:{lineno}: expected 1-4 tags, found {len(tags)}")
            unknown = [t for t in tags if t not in allowed_tags]
            if unknown:
                errors.append(f"{rel}:{lineno}: unknown tag(s): {', '.join(unknown)}")

            # Check optional <details> kudos block immediately following the entry
            if i + 1 < len(lines) and "<details>" in lines[i + 1]:
                i += 1
                details_start = i + 1
                open_match = DETAILS_OPEN_RE.match(lines[i])
                if not open_match:
                    errors.append(
                        f"{rel}:{details_start}: invalid <details> summary; "
                        "expected `  <details><summary>Used by N teams</summary>`"
                    )
                    i += 1
                    continue

                claimed_count = int(open_match.group(1))
                actual_count = 0
                closed = False
                i += 1

                while i < len(lines):
                    if DETAILS_CLOSE_RE.match(lines[i]):
                        closed = True
                        break
                    if CITATION_BULLET_RE.match(lines[i]):
                        actual_count += 1
                    elif lines[i].strip():
                        errors.append(
                            f"{rel}:{i + 1}: unexpected line inside <details> block: {lines[i]!r}"
                        )
                    i += 1

                if not closed:
                    errors.append(f"{rel}:{details_start}: unclosed <details> block")
                elif actual_count != claimed_count:
                    errors.append(
                        f"{rel}:{details_start}: summary says 'Used by {claimed_count}' "
                        f"but found {actual_count} citation(s)"
                    )

            i += 1
            continue

        errors.append(f"{rel}:{lineno}: unexpected content in '{current_category}': {line!r}")
        i += 1

    return errors


def main() -> int:
    allowed_tags = load_allowed_tags(CONTRIBUTING_PATH)
    licensing = get_spdx_licensing() if get_spdx_licensing else None

    all_errors: list[str] = []
    for path in DIVISION_FILES:
        all_errors.extend(validate_file(path, allowed_tags, licensing))

    if all_errors:
        print("Validation failed:\n" + "\n".join(f"  - {e}" for e in all_errors), file=sys.stderr)
        return 1

    print(f"All checks passed ({len(DIVISION_FILES)} division files, {len(allowed_tags)} allowed tags).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
