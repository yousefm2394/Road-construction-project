#!/usr/bin/env python3
"""
combine_dependency_duration_tables.py

Standalone tool to combine:
- A dependency table (with predecessors)
- A duration table (with durations)

Into ONE markdown table written to output/ (default).

It is robust to phased vs non-phased IDs:
  S01-P1-A01  -> normalized key P1-A01
  P1-A01      -> normalized key P1-A01

Usage examples:
  python combine_dependency_duration_tables.py \
    --dependency-md output/project_dependencies.md \
    --duration-md   output/project_activity_durations.md \
    --out-md        output/project_dependencies_durations_combined.md

If you don't pass args, it will try common defaults.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

try:
    from crewai.tools import tool
except Exception:
    from crewai import tool


#_attach_as_tool = True
# from crewai.tools import tool
# @tool("combine_dependency_and_duration_tables")
def combine_dependency_and_duration_tables(
    dependency_md: str,
    duration_md: str,
    *,
    prefer_dependency_ids: bool = True,
) -> str:
    """
    Combine dependency + duration markdown tables into one markdown table string.

    Parameters
    ----------
    dependency_md : str
        Markdown table containing at least Activity ID + predecessors.
    duration_md : str
        Markdown table containing at least Activity ID + duration.
    prefer_dependency_ids : bool
        If True, output Activity ID column uses the ID from the dependency table
        (often phased). If False, uses the ID from the duration table when available.

    Returns
    -------
    str : combined markdown table
    """
    dep_headers, dep_rows = parse_markdown_table(dependency_md)
    dur_headers, dur_rows = parse_markdown_table(duration_md)

    if not dep_rows:
        raise ValueError("Dependency table parsing produced 0 rows. Is the markdown table valid?")
    if not dur_rows:
        raise ValueError("Duration table parsing produced 0 rows. Is the markdown table valid?")

    # Detect columns
    dep_aid_col = find_header(dep_headers, ["Activity ID", "Activity Id", "ActivityID"])
    dep_pred_col = find_header(dep_headers, ["Predecessors (Activity IDs)", "Predecessors", "Predecessor", "Pred"])
    dep_phase_col = find_header(dep_headers, ["Phase number", "Phase", "Phase No", "Phase No."])
    dep_mile_col = find_header(dep_headers, ["Milestone name", "Milestone", "Milestone Name"])
    dep_aname_col = find_header(dep_headers, ["Activity name", "Activity Name", "Activity"])

    dur_aid_col = find_header(dur_headers, ["Activity ID", "Activity Id", "ActivityID"])
    dur_duration_col = find_duration_header(dur_headers)

    if not dep_aid_col:
        raise ValueError("Dependency table is missing an Activity ID column.")
    if not dur_aid_col:
        raise ValueError("Duration table is missing an Activity ID column.")
    if not dur_duration_col:
        raise ValueError("Duration table is missing a duration-like column (e.g., 'Duration (days)').")

    # Build durations lookup by normalized activity id
    dur_by_key: Dict[str, Dict[str, str]] = {}
    for r in dur_rows:
        aid = (r.get(dur_aid_col, "") or "").strip()
        key = normalize_activity_id(aid)
        dur_by_key[key] = r

    combined_headers = [
        "Phase number",
        "Milestone name",
        "Activity ID",
        "Activity name",
        "Duration (days)",
        "Predecessors (Activity IDs)",
    ]

    combined_rows: List[Dict[str, Any]] = []
    missing_duration = 0

    for r in dep_rows:
        dep_aid = (r.get(dep_aid_col, "") or "").strip()
        key = normalize_activity_id(dep_aid)

        dur_row = dur_by_key.get(key)
        duration_val = ""
        duration_aid = ""

        if dur_row:
            duration_val = (dur_row.get(dur_duration_col, "") or "").strip()
            duration_aid = (dur_row.get(dur_aid_col, "") or "").strip()
        else:
            missing_duration += 1

        out_aid = dep_aid if prefer_dependency_ids else (duration_aid or dep_aid)

        combined_rows.append(
            {
                "Phase number": (r.get(dep_phase_col, "") if dep_phase_col else "") or "",
                "Milestone name": (r.get(dep_mile_col, "") if dep_mile_col else "") or "",
                "Activity ID": out_aid,
                "Activity name": (r.get(dep_aname_col, "") if dep_aname_col else "") or "",
                "Duration (days)": duration_val,
                "Predecessors (Activity IDs)": (r.get(dep_pred_col, "") if dep_pred_col else "") or "",
            }
        )

    # Optional: warn inline by appending a comment row? No—keep it clean.
    # Caller can decide what to do with missing_duration count.

    return render_markdown_table(combined_headers, combined_rows)


@tool("combine_dependency_and_duration_tables_tool")
def combine_dependency_and_duration_tables_tool(
    dependency_md_path: str = "output/project_dependencies.md",
    duration_md_path: str = "output/project_activity_durations.md",
    output_md_path: str = "output/project_dependencies_durations_combined.md",
) -> str:
    """Combine dependency and duration markdown tables and write one output markdown file."""
    dep_path = Path(dependency_md_path)
    dur_path = Path(duration_md_path)
    out_path = Path(output_md_path)

    if not dep_path.exists():
        raise FileNotFoundError(f"Dependency markdown not found: {dep_path}")
    if not dur_path.exists():
        raise FileNotFoundError(f"Duration markdown not found: {dur_path}")

    combined_md = combine_dependency_and_duration_tables(
        dep_path.read_text(encoding="utf-8"),
        dur_path.read_text(encoding="utf-8"),
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(combined_md, encoding="utf-8")
    return f"Combined table written to: {out_path.as_posix()}"


# -------------------------
# Helpers
# -------------------------

def normalize_activity_id(aid: str) -> str:
    """
    Normalize IDs between phased and non-phased tables.

    S01-P1-A01 -> P1-A01
    P1-A01     -> P1-A01
    """
    aid = (aid or "").strip()
    return re.sub(r"^S\d+\-", "", aid)


def parse_markdown_table(md: str) -> Tuple[List[str], List[Dict[str, str]]]:
    """
    Parse a GitHub-style markdown table into (headers, rows).
    """
    lines = [ln.strip() for ln in (md or "").splitlines() if ln.strip()]
    table_lines = [ln for ln in lines if ln.startswith("|") and ln.endswith("|")]

    if len(table_lines) < 2:
        return [], []

    headers = [h.strip() for h in table_lines[0].strip("|").split("|")]

    rows: List[Dict[str, str]] = []
    for ln in table_lines[2:]:
        cols = [c.strip() for c in ln.strip("|").split("|")]
        if len(cols) < len(headers):
            cols += [""] * (len(headers) - len(cols))
        cols = cols[: len(headers)]
        rows.append(dict(zip(headers, cols)))

    return headers, rows


def render_markdown_table(headers: List[str], rows: List[Dict[str, Any]]) -> str:
    def esc(x: Any) -> str:
        s = "" if x is None else str(x)
        return s.replace("\n", " ").strip()

    out: List[str] = []
    out.append("| " + " | ".join(headers) + " |")
    out.append("|" + "|".join(["---"] * len(headers)) + "|")
    for r in rows:
        out.append("| " + " | ".join(esc(r.get(h, "")) for h in headers) + " |")
    return "\n".join(out) + "\n"


def find_header(headers: List[str], candidates: List[str]) -> str:
    """
    Return the first header from `headers` that matches any candidate (case-insensitive).
    """
    norm = {h.lower().strip(): h for h in headers}
    for c in candidates:
        h = norm.get(c.lower().strip())
        if h:
            return h
    # Try fuzzy contains
    for h in headers:
        hl = h.lower()
        for c in candidates:
            if c.lower() in hl:
                return h
    return ""


def find_duration_header(headers: List[str]) -> str:
    """
    Find a column that likely represents duration.
    Prefers 'Duration (days)' then any header containing 'duration'.
    """
    exact = find_header(headers, ["Duration (days)", "Duration (Days)", "Duration"])
    if exact:
        return exact
    for h in headers:
        if "duration" in h.lower():
            return h
    return ""


def _pick_existing_path(paths: List[Path]) -> Path:
    for p in paths:
        if p.exists():
            return p
    return paths[0]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Combine dependency + duration markdown tables into one table."
    )
    parser.add_argument(
        "--dependency-md",
        type=str,
        default="",
        help="Path to dependency markdown table (default: try common output/* names).",
    )
    parser.add_argument(
        "--duration-md",
        type=str,
        default="",
        help="Path to duration markdown table (default: try common output/* names).",
    )
    parser.add_argument(
        "--out-md",
        type=str,
        default="output/project_dependencies_durations_combined.md",
        help="Output path for combined markdown table.",
    )
    parser.add_argument(
        "--prefer-dependency-ids",
        action="store_true",
        help="Prefer Activity IDs from dependency table (useful when it is phased).",
    )

    parser.add_argument(
    "--prefer-duration-ids",
    action="store_true",
    help="Prefer Activity IDs from duration table (default is dependency/phased IDs).",
    )

    args = parser.parse_args()

    # Common defaults (you can adjust to your repo naming)
    dep_candidates = [
        Path("output/project_dependencies.md"),
        Path("output/project_dependencies_phased.md"),
        Path("output/project_activity_dependencies.md"),
        Path("output/project_activities_dependencies.md"),
    ]
    dur_candidates = [
        Path("output/project_activity_durations.md"),
        Path("output/project_durations.md"),
        Path("output/project_activity_durations_phased.md"),
        Path("output/project_activities_durations.md"),
    ]

    dep_path = Path(args.dependency_md) if args.dependency_md else _pick_existing_path(dep_candidates)
    dur_path = Path(args.duration_md) if args.duration_md else _pick_existing_path(dur_candidates)

    if not dep_path.exists():
        raise FileNotFoundError(
            f"Dependency markdown table not found. Tried: {dep_path} (and common defaults). "
            f"Pass --dependency-md explicitly."
        )
    if not dur_path.exists():
        raise FileNotFoundError(
            f"Duration markdown table not found. Tried: {dur_path} (and common defaults). "
            f"Pass --duration-md explicitly."
        )

    dependency_md = dep_path.read_text(encoding="utf-8")
    duration_md = dur_path.read_text(encoding="utf-8")

    combined_md = combine_dependency_and_duration_tables(
        dependency_md,
        duration_md,
        prefer_dependency_ids=not args.prefer_duration_ids,
    )

    out_path = Path(args.out_md)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(combined_md, encoding="utf-8")

    print(f"Combined table written to: {out_path}")
    print(f"Dependency source: {dep_path}")
    print(f"Duration source:   {dur_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
