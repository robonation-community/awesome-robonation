#!/usr/bin/env python3
"""Parse a GitHub Issue Form submission and apply the change for an auto-PR."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

ENTRY_NAME_RE = re.compile(r"^[-*]\s+\*\*\[([^\]]+)\]\(")
DETAILS_OPEN_RE = re.compile(r"^(\s*<details>\s*<summary>Used by )(\d+)( teams?</summary>\s*)$")


def parse_issue_form(body: str) -> dict[str, str]:
    """Parse GitHub Issue Form '### Heading' sections into a dict."""
    sections: dict[str, str] = {}
    current_key: str | None = None
    buffer: list[str] = []

    for line in body.splitlines():
        if line.startswith("### "):
            if current_key is not None:
                sections[current_key] = "\n".join(buffer).strip()
            current_key = line[4:].strip()
            buffer = []
        else:
            buffer.append(line)

    if current_key is not None:
        sections[current_key] = "\n".join(buffer).strip()

    for key, val in list(sections.items()):
        if val == "_No response_":
            sections[key] = ""

    return sections


def resolve_division_file(division_value: str) -> Path:
    """Map the Division dropdown value to the corresponding Markdown file."""
    if "awesome-introductory.md" in division_value:
        return REPO_ROOT / "awesome-introductory.md"
    if "awesome-autonomous.md" in division_value:
        return REPO_ROOT / "awesome-autonomous.md"
    raise ValueError(f"Unrecognized division: {division_value!r}")


def format_tags(raw_tags: str) -> list[str]:
    """Normalize comma/space-separated tags into lowercase tokens."""
    tokens = re.split(r"[,\s]+", raw_tags.strip())
    return [t.strip("`").lower() for t in tokens if t.strip("`")]


def insert_entry_alphabetically(target: Path, category: str, entry_name: str, entry_line: str) -> bool:
    """Insert entry_line under '## <category>' in alphabetical order. Returns True if category matched."""
    lines = target.read_text(encoding="utf-8").splitlines()
    cat_idx: int | None = None

    for idx, line in enumerate(lines):
        if line.startswith("## ") and line[3:].strip().lower() == category.strip().lower():
            cat_idx = idx
            break

    if cat_idx is None:
        return False

    section_end = len(lines)
    for idx in range(cat_idx + 1, len(lines)):
        if lines[idx].startswith("## "):
            section_end = idx
            break

    # Find the first existing entry whose name sorts after entry_name
    insert_at = section_end
    for idx in range(cat_idx + 1, section_end):
        m = ENTRY_NAME_RE.match(lines[idx])
        if m and m.group(1).lower() > entry_name.lower():
            insert_at = idx
            break

    # If inserting at the end of the section, place before trailing blank lines
    if insert_at == section_end:
        while insert_at > cat_idx + 1 and not lines[insert_at - 1].strip():
            insert_at -= 1

    # Remove placeholder comment if present and section has no entries yet
    lines_to_insert = [entry_line]
    if insert_at > cat_idx + 1 and lines[insert_at - 1].strip().startswith("<!--"):
        lines.pop(insert_at - 1)
        insert_at -= 1

    lines[insert_at:insert_at] = lines_to_insert
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return True


def add_kudos_citation(target: Path, entry_name: str, citation_line: str) -> bool:
    """Add or update the <details> kudos block for entry_name. Returns True if entry was found."""
    lines = target.read_text(encoding="utf-8").splitlines()
    entry_idx: int | None = None

    for idx, line in enumerate(lines):
        m = ENTRY_NAME_RE.match(line)
        if m and m.group(1).strip().lower() == entry_name.strip().lower():
            entry_idx = idx
            break

    if entry_idx is None:
        return False

    if entry_idx + 1 < len(lines) and "<details>" in lines[entry_idx + 1]:
        open_idx = entry_idx + 1
        m = DETAILS_OPEN_RE.match(lines[open_idx])
        if not m:
            raise ValueError(f"Unexpected <details> header at line {open_idx + 1}: {lines[open_idx]!r}")
        new_count = int(m.group(2)) + 1
        noun = "team" if new_count == 1 else "teams"
        lines[open_idx] = f"  <details><summary>Used by {new_count} {noun}</summary>"

        close_idx = open_idx + 1
        while close_idx < len(lines) and "</details>" not in lines[close_idx]:
            close_idx += 1

        insert_at = close_idx
        while insert_at > open_idx + 1 and not lines[insert_at - 1].strip():
            insert_at -= 1
        lines.insert(insert_at, citation_line)
    else:
        block = [
            "  <details><summary>Used by 1 team</summary>",
            "",
            citation_line,
            "",
            "  </details>",
        ]
        lines[entry_idx + 1 : entry_idx + 1] = block

    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return True


def handle_entry_submission(sections: dict[str, str], issue_num: str, issue_author: str) -> tuple[str, str]:
    """Process an entry-submission issue and return (pr_title, pr_body)."""
    division = sections.get("Division", "")
    category = sections.get("Category", "")
    name = sections.get("Project / Resource Name", "")
    url = sections.get("Resource URL", "")
    description = " ".join(sections.get("Short Description", "").splitlines()).strip()
    license_id = sections.get("SPDX License ID", "").strip("` ")
    contributor = sections.get("Contributor", "")
    tags = format_tags(sections.get("Tags (1 to 4)", ""))
    third_party_raw = sections.get("Attribution Check", "")
    is_third_party = "[x]" in third_party_raw.lower()

    target = resolve_division_file(division)
    tags_md = " ".join(f"`{t}`" for t in tags)
    entry_line = f"- **[{name}]({url})** — {description} (`{license_id}` · by {contributor} · {tags_md})"

    inserted = insert_entry_alphabetically(target, category, name, entry_line)
    placement_note = (
        f"Inserted under `## {category}` in `{target.name}`."
        if inserted
        else f"⚠️ Category `## {category}` was not found in `{target.name}`; moderator placement needed.\n\nSuggested entry:\n```markdown\n{entry_line}\n```"
    )

    pr_title = f"Add entry: {name}"
    pr_body = f"""Closes #{issue_num}

Submitted by @{issue_author} via the **Submit an Entry** issue form.

### Submission Summary
- **Division:** `{target.name}`
- **Category:** `{category}`
- **Contributor:** {contributor}
- **License:** `{license_id}`
- **Tags:** {tags_md or "_none_"}
- **Third-party resource (not created by submitter/org):** {"Yes" if is_third_party else "No"}

### Placement
{placement_note}

---

### Moderator Review Checklist *(to be checked by moderators only)*
- [ ] Placed in the right division (`awesome-introductory.md` vs. `awesome-autonomous.md`) and category, in alphabetical order
- [ ] Link resolves and is not a duplicate of an existing entry
- [ ] License matches the upstream repository/resource and uses a valid SPDX ID
- [ ] Contributor attribution is accurate (and third-party status verified if checked)
- [ ] Uses 1–4 valid tags from the allowlist in `CONTRIBUTING.md`
- [ ] Description is concise, objective, and accurate
"""
    return pr_title, pr_body


def handle_kudos_submission(sections: dict[str, str], issue_num: str, issue_author: str) -> tuple[str, str]:
    """Process a kudos issue and return (pr_title, pr_body)."""
    division = sections.get("Division", "")
    entry_name = sections.get("Listed Entry Name", "")
    team_name = sections.get("Your Team Name", "")
    team_url = sections.get("Team URL (optional)", "")
    comp_year = sections.get("Competition & Year", "")
    note = sections.get("Short Usage Note (optional)", "")

    target = resolve_division_file(division)
    team_md = f"[{team_name}]({team_url})" if team_url else team_name
    note_md = f" — {note}" if note else ""
    citation_line = f"  - {team_md} ({comp_year}){note_md}"

    updated = add_kudos_citation(target, entry_name, citation_line)
    placement_note = (
        f"Added kudos citation to **{entry_name}** in `{target.name}`."
        if updated
        else f"⚠️ Entry **{entry_name}** was not found in `{target.name}`; moderator placement needed.\n\nSuggested citation:\n```markdown\n{citation_line}\n```"
    )

    pr_title = f"Add kudos for {entry_name} ({team_name})"
    pr_body = f"""Closes #{issue_num}

Submitted by @{issue_author} via the **Add Team Kudos** issue form.

### Placement
{placement_note}

---

### Moderator Review Checklist *(to be checked by moderators only)*
- [ ] Entry name matches an existing listing in `{target.name}`
- [ ] Citation represents genuine team usage
"""
    return pr_title, pr_body


def main() -> int:
    issue_body = os.environ["ISSUE_BODY"]
    issue_labels = os.environ.get("ISSUE_LABELS", "")
    issue_title = os.environ.get("ISSUE_TITLE", "")
    issue_num = os.environ["ISSUE_NUMBER"]
    issue_author = os.environ["ISSUE_AUTHOR"]
    out_dir = Path(os.environ.get("OUT_DIR", "/tmp"))

    sections = parse_issue_form(issue_body)
    labels = {lbl.strip() for lbl in issue_labels.split(",") if lbl.strip()}

    if "entry-submission" in labels or issue_title.startswith("[Entry]:") or "Project / Resource Name" in sections:
        pr_title, pr_body = handle_entry_submission(sections, issue_num, issue_author)
    elif "kudos" in labels or issue_title.startswith("[Kudos]:") or "Listed Entry Name" in sections:
        pr_title, pr_body = handle_kudos_submission(sections, issue_num, issue_author)
    else:
        print(f"Skipping issue #{issue_num}: unsupported labels {labels}", file=sys.stderr)
        return 0

    (out_dir / "pr_title.txt").write_text(pr_title, encoding="utf-8")
    (out_dir / "pr_body.md").write_text(pr_body, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
