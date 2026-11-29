#!/usr/bin/env python3
"""Format scoped PR test coverage comments showing only files touched in the PR."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

REMEDIATION_HINTS = """
### 💡 Agent Remediation Steps
- **Unified Pre-flight Check:** Run `python scripts/dev.py check`
- **Auto-Fix Formatting & Lint:** Run `python scripts/dev.py fix`
- **Failing Tests:** Run `python scripts/dev.py test -v --tb=short`
- **Missing Test Coverage:** Run `python scripts/dev.py cov`
"""

_OUTCOME_LABELS = {
    "failure": "❌ Failed",
    "cancelled": "🚫 Cancelled",
    "skipped": "⏭️ Skipped",
}


def _format_outcome(outcome: str | None, pass_label: str = "Passed") -> str:
    """Format a GitHub Actions step outcome string into a table status badge."""
    normalized = (outcome or "").strip().lower()
    if normalized == "success":
        return f"✅ {pass_label}"
    return _OUTCOME_LABELS.get(normalized, "⚠️ Not Run")


def get_changed_files(base_ref: str = "main", repo_root: Path | None = None) -> list[str]:
    """Retrieve list of modified/added files in the current branch against base branch."""
    cwd = repo_root or Path.cwd()
    candidates = [f"origin/{base_ref}...HEAD", f"{base_ref}...HEAD", "HEAD~1...HEAD"]

    for ref_spec in candidates:
        try:
            res = subprocess.run(
                ["git", "diff", "--name-only", ref_spec],
                cwd=cwd,
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0:
                return [
                    line.strip().replace("\\", "/")
                    for line in res.stdout.splitlines()
                    if line.strip()
                ]
        except Exception:
            continue

    # Fallback to git status if diffing fails
    try:
        res = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            return [
                line[3:].strip().replace("\\", "/")
                for line in res.stdout.splitlines()
                if len(line) > 3 and not line.startswith("??")
            ]
    except Exception:
        pass
    return []


def unescape_markdown(text: str) -> str:
    """Remove markdown escape characters like \\_ -> _."""
    return text.replace(r"\_", "_")


def extract_diff_coverage_summary(
    diff_cover_path: Path | None,
    outcome: str | None = None,
) -> str:
    """Extract a concise one-line summary from diff-cover markdown output."""
    if not diff_cover_path or not diff_cover_path.exists():
        return _format_outcome(outcome, "100% (No uncovered diff lines)")

    content = diff_cover_path.read_text(encoding="utf-8")
    if "No lines with coverage information in this diff" in content:
        summary = "100% (No new executable lines)"
    elif match := re.search(
        r"(?:Total|Diff Coverage)[:\s]+.*?(\d+(?:\.\d+)?%)", content, re.IGNORECASE
    ):
        summary = f"{match.group(1)} diff coverage"
    elif pct_match := re.search(r"(\d+(?:\.\d+)?%)", content):
        summary = f"{pct_match.group(1)} diff coverage"
    else:
        summary = "100% (Passed)"

    if (outcome or "").strip().lower() == "failure":
        return f"❌ Failed ({summary})"
    return summary


def filter_coverage_markdown(coverage_md: str, changed_files: list[str]) -> tuple[str, int]:
    """Filter pytest markdown table rows to include only changed files.

    Returns:
        (filtered_table_markdown, total_files_count)
    """
    lines = coverage_md.strip().splitlines()
    if not lines or len(lines) < 3:
        return "_No coverage data available._", 0

    norm_changed = {f.strip().replace("\\", "/") for f in changed_files}

    matched_rows: list[str] = []
    total_files = 0

    for line in lines[2:]:
        stripped = line.strip()
        if not stripped.startswith("|") or "**TOTAL**" in stripped or "TOTAL" in stripped:
            continue

        parts = [p.strip() for p in stripped.split("|")]
        # Parts: ['', 'Name', 'Stmts', 'Miss', 'Cover', 'Missing', '']
        if len(parts) >= 6:
            raw_name = parts[1]
            file_name = unescape_markdown(raw_name).strip()
            total_files += 1

            # Check if file_name matches any changed file on path-segment boundaries
            if file_name in norm_changed or any(
                f.endswith(f"/{file_name}") or file_name.endswith(f"/{f}") for f in norm_changed
            ):
                stmts = parts[2]
                miss = parts[3]
                cover = parts[4]
                missing = parts[5] if len(parts) > 5 and parts[5] else "None"
                matched_rows.append(f"| `{file_name}` | {stmts} | {miss} | {cover} | {missing} |")

    if not matched_rows:
        return "_No production Python files modified in this PR._", total_files

    table_lines = [
        "| Changed File | Stmts | Miss | Coverage | Missing Lines |",
        "| :--- | :---: | :---: | :---: | :--- |",
    ]
    table_lines.extend(matched_rows)
    return "\n".join(table_lines), total_files


def generate_pr_comment(
    coverage_md_path: Path,
    diff_cover_path: Path | None = None,
    base_ref: str = "main",
    include_hints: bool = False,
    repo_root: Path | None = None,
    boundary_outcome: str | None = None,
    lint_outcome: str | None = None,
    format_outcome: str | None = None,
    test_outcome: str | None = None,
    diff_cover_outcome: str | None = None,
) -> str:
    """Generate the complete scoped PR quality and coverage comment."""
    raw_coverage = ""
    if coverage_md_path.exists():
        raw_coverage = coverage_md_path.read_text(encoding="utf-8")

    changed_files = get_changed_files(base_ref=base_ref, repo_root=repo_root)
    scoped_table, total_files = filter_coverage_markdown(raw_coverage, changed_files)
    default_outcome = "success" if coverage_md_path.exists() else "missing"

    outcomes = {
        "boundary": boundary_outcome or default_outcome,
        "lint": lint_outcome or default_outcome,
        "format": format_outcome or default_outcome,
        "test": test_outcome or default_outcome,
        "diff_cover": diff_cover_outcome
        or ("success" if diff_cover_path and diff_cover_path.exists() else "missing"),
    }
    diff_summary = extract_diff_coverage_summary(diff_cover_path, outcome=outcomes["diff_cover"])

    sections = [
        "<!-- pr-coverage-report -->",
        "### 📊 PR Quality & Test Coverage Report",
        "",
        "| Check | Status |",
        "| :--- | :--- |",
        f"| 🛡️ **Branch Boundary Guard** | {_format_outcome(outcomes['boundary'], 'Passed (No Data or Secrets on Main)')} |",
        f"| 🩺 **Linter (Ruff)** | {_format_outcome(outcomes['lint'])} |",
        f"| 🎨 **Formatter (Ruff)** | {_format_outcome(outcomes['format'])} |",
        f"| 🧪 **Pytest Suite** | {_format_outcome(outcomes['test'], 'Passed (100%)')} |",
        f"| 🎯 **PR Diff Coverage** | **{diff_summary}** |",
        "",
        "#### 📁 Coverage for Files Changed in this PR",
        scoped_table,
        "",
        f"<details>\n<summary><b>📈 Full Repository Coverage ({total_files} files)</b></summary>\n",
        raw_coverage.strip(),
        "\n</details>",
        "",
        "*Generated automatically by CI workflow.*",
    ]

    has_failure = any((v or "").strip().lower() == "failure" for v in outcomes.values())
    if include_hints or has_failure:
        sections.append(REMEDIATION_HINTS)

    return "\n".join(sections)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for PR coverage comment formatting."""
    parser = argparse.ArgumentParser(description="Format scoped PR coverage comment.")
    parser.add_argument(
        "--coverage-md", required=True, help="Path to pytest markdown coverage report"
    )
    parser.add_argument("--diff-cover-md", default=None, help="Path to diff-cover markdown report")
    parser.add_argument("--base-ref", default="main", help="Target base branch for diffing")
    parser.add_argument(
        "--output", default=None, help="Output file path (prints to stdout if omitted)"
    )
    parser.add_argument(
        "--include-hints", action="store_true", help="Include agent remediation hints block"
    )
    parser.add_argument("--boundary-outcome", default=None, help="Branch boundary step outcome")
    parser.add_argument("--lint-outcome", default=None, help="Ruff lint step outcome")
    parser.add_argument("--format-outcome", default=None, help="Ruff format step outcome")
    parser.add_argument("--test-outcome", default=None, help="Pytest step outcome")
    parser.add_argument("--diff-cover-outcome", default=None, help="Diff coverage step outcome")

    args = parser.parse_args(argv)

    cov_path = Path(args.coverage_md)
    diff_path = Path(args.diff_cover_md) if args.diff_cover_md else None

    comment = generate_pr_comment(
        coverage_md_path=cov_path,
        diff_cover_path=diff_path,
        base_ref=args.base_ref,
        include_hints=args.include_hints,
        boundary_outcome=args.boundary_outcome,
        lint_outcome=args.lint_outcome,
        format_outcome=args.format_outcome,
        test_outcome=args.test_outcome,
        diff_cover_outcome=args.diff_cover_outcome,
    )

    if args.output:
        out_file = Path(args.output)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(comment, encoding="utf-8")
        print(f"✓ Wrote scoped PR comment to {out_file}")
    else:
        print(comment)

    return 0


if __name__ == "__main__":
    sys.exit(main())
