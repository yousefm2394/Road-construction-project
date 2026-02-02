#!/usr/bin/env python3
"""
dependencies_by_milestone.py

Reads output/project_activities_phased.md (markdown table) and generates a dependencies
table using milestone-based rules:

- PARALLEL_BY_SEGMENT for earthworks/drainage/subgrade + ancillaries
- SERIES_BY_SEGMENT for base/subbase + binder + surface (pavement layers)
- Ancillaries are optional (driven by road_requirements.json["ancillary_works"])
- Ancillaries are anchored AFTER the segment's Surface milestone (conservative, stable)
- Adds SUPER_START predecessors to nodes with no preds, and SUPER_FINISH successors to nodes with no succs (if those nodes exist)

Writes: output/project_dependencies.md (or src/rcp/output/project_dependencies.md in gradio mode)
"""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path
from typing import Dict, List, Tuple, Set, Optional

from crewai.tools import tool


# --- Match phase_by_length.py output routing ---
PROJECT_ROOT = Path(__file__).resolve().parents[3]
PROJECT_ROOT_required = Path(__file__).resolve().parents[1]
OUTPUT_CLI = PROJECT_ROOT / "output"
OUTPUT_GRADIO = PROJECT_ROOT / "src" / "rcp" / "output"

USE_GRADIO = os.getenv("RCP_MODE") == "gradio"
OUTPUT_DIR = OUTPUT_GRADIO if USE_GRADIO else OUTPUT_CLI


# -----------------------------
# Robust markdown table parsing (same spirit as phase_by_length.py)
# -----------------------------
def parse_md_table(md: str) -> Tuple[List[str], List[List[str]]]:
    """
    Parses a simple markdown table.
    Returns (headers, rows)
    """
    lines = [ln.rstrip("\n") for ln in md.splitlines() if ln.strip()]

    # Strip code fences like ``` or ```markdown
    lines = [ln for ln in lines if not ln.strip().startswith("```")]

    # Find the first plausible markdown table header + separator
    start = None
    for i in range(len(lines) - 1):
        if lines[i].lstrip().startswith("|") and "|" in lines[i] and "|" in lines[i + 1]:
            start = i
            break

    if start is None or (len(lines) - start) < 3:
        raise ValueError("Input does not look like a markdown table.")

    header_line = lines[start]
    data_lines = lines[start + 2:]  # skip separator line at start+1

    def split_row(line: str) -> List[str]:
        core = line.strip().strip("|")
        return [c.strip() for c in core.split("|")]

    headers = split_row(header_line)

    rows: List[List[str]] = []
    for ln in data_lines:
        if not ln.strip().startswith("|"):
            continue
        r = split_row(ln)

        # Normalize row width to headers
        if len(r) < len(headers):
            r = r + [""] * (len(headers) - len(r))
        elif len(r) > len(headers):
            r = r[: len(headers)]
        rows.append(r)

    if not rows:
        raise ValueError("No data rows found in the markdown table.")

    return headers, rows


def render_md_table(headers: List[str], rows: List[List[str]]) -> str:
    header_line = "| " + " | ".join(headers) + " |"
    sep_line = "| " + " | ".join(["-" * max(3, len(h)) for h in headers]) + " |"
    out = [header_line, sep_line]
    for r in rows:
        out.append("| " + " | ".join(r) + " |")
    return "\n".join(out) + "\n"


# -----------------------------
# Milestone classification
# -----------------------------
def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def _segment_from_activity_id(activity_id: str) -> str:
    # e.g., "S01-P4-A02" -> "S01"
    m = re.match(r"^(S\d+)-", (activity_id or "").strip())
    return m.group(1) if m else ""


def _segment_key(seg: str) -> int:
    m = re.match(r"^S(\d+)$", (seg or "").strip())
    return int(m.group(1)) if m else 10**9


def _activity_seq_key(activity_id: str) -> Tuple[int, int]:
    """
    Sort within milestone by:
      - P number (milestone index): S01-P4-A01 -> 4
      - A number: A01 -> 1
    """
    p = 10**9
    a = 10**9
    mp = re.search(r"-P(\d+)-", activity_id or "")
    ma = re.search(r"-A(\d+)$", activity_id or "")
    if mp:
        p = int(mp.group(1))
    if ma:
        a = int(ma.group(1))
    return (p, a)


# Core categories
CORE_ORDER = [
    "earthworks",
    "drainage",
    "subgrade",
    "base",      # includes base + sub-base
    "binder",
    "surface",
    "ancillary", # optional group
    "qa",
    "final",
    "handover",
]

# SERIES-by-segment categories (your decision)
SERIES_CATEGORIES = {"base", "binder", "surface"}

CATEGORY_KEYWORDS: Dict[str, List[str]] = {
    "earthworks": ["earthwork", "earthworks"],
    "drainage": ["drainage", "drain", "culvert", "side drain", "side drains"],
    "subgrade": ["subgrade"],
    "base": ["base", "sub-base", "subbase", "base course", "asphalt base"],
    "binder": ["binder","binder", "binder course"],
    "surface": ["surface", "asphalt", "paving", "pavement", "wearing", "wearing course"],
    "qa": ["quality", "qa", "qc", "quality assurance", "quality control"],
    "final": ["final inspection", "inspection"],
    "handover": ["handover", "hand over"],
}

ANCILLARY_KEYWORDS: Dict[str, List[str]] = {
    "Street lighting": ["lighting", "street lighting"],
    "Signage & Markings": ["signage", "marking", "markings"],
    "Sidewalks": ["sidewalk", "sidewalks", "curb", "curbs"],
    "Bus bays/Stops": ["bus bay", "bus bays", "bus stop", "bus stops", "stop", "stops"],
    "Median/Footpaths": ["median", "footpath", "footpaths"],
}


def classify_milestone(milestone_name: str, ancillary_selected: Optional[List[str]]) -> str:
    ms = _norm(milestone_name)

    # Determine which ancillaries are "enabled"
    if ancillary_selected is None:
        selected = set(_norm(k) for k in ANCILLARY_KEYWORDS.keys())
    else:
        selected = set(_norm(k) for k in ancillary_selected)

    # Ancillary detection (only if enabled)
    for anc_label, kws in ANCILLARY_KEYWORDS.items():
        if _norm(anc_label) in selected:
            for kw in kws:
                if _norm(kw) in ms:
                    return "ancillary"

    # Core detection
    for cat, kws in CATEGORY_KEYWORDS.items():
        for kw in kws:
            if _norm(kw) in ms:
                return cat

    return "ignore"


# -----------------------------
# Main dependency build
# -----------------------------
def build_dependency_rows(
    headers: List[str],
    base_rows: List[List[str]],
    ancillary_selected: Optional[List[str]],
) -> List[List[str]]:
    """
    Returns rows for a dependency table with columns:
      Phase number | Milestone name | Activity ID | Activity name | Predecessors (Activity IDs)
    """

    def idx(col_name: str) -> int:
        for i, h in enumerate(headers):
            if h.strip().lower() == col_name.strip().lower():
                return i
        raise ValueError(f"Required column not found: {col_name!r}. Headers={headers!r}")

    i_phase = idx("Phase number")
    i_mstone = idx("Milestone name")
    i_id = idx("Activity ID")
    i_name = idx("Activity name")

    # Detect super nodes
    ids = [str(r[i_id]).strip() for r in base_rows]
    has_super_start = "SUPER_START" in ids
    has_super_finish = "SUPER_FINISH" in ids

    # Keep real activity rows (exclude super nodes from dependency logic; we add them later)
    real_rows = [r for r in base_rows if str(r[i_id]).strip() not in ("SUPER_START", "SUPER_FINISH")]

    # Group: segment -> milestone -> list[row_index_in_real_rows]
    seg_ms_to_indices: Dict[str, Dict[str, List[int]]] = {}
    seg_ms_cat: Dict[Tuple[str, str], str] = {}

    for ri, r in enumerate(real_rows):
        aid = str(r[i_id]).strip()
        ms = str(r[i_mstone]).strip()
        seg = _segment_from_activity_id(aid)

        seg_ms_to_indices.setdefault(seg, {}).setdefault(ms, []).append(ri)
        seg_ms_cat[(seg, ms)] = classify_milestone(ms, ancillary_selected)

    # Sort activities within milestone by Activity ID sequence
    for seg, ms_map in seg_ms_to_indices.items():
        for ms, idxs in ms_map.items():
            idxs.sort(key=lambda k: _activity_seq_key(str(real_rows[k][i_id]).strip()))

    # Build edges: predecessor -> successor
    edges: Set[Tuple[str, str]] = set()

    # 1) Within each milestone: chain activities by A-order
    for seg, ms_map in seg_ms_to_indices.items():
        for ms, idxs in ms_map.items():
            for j in range(len(idxs) - 1):
                u = str(real_rows[idxs[j]][i_id]).strip()
                v = str(real_rows[idxs[j + 1]][i_id]).strip()
                edges.add((u, v))

    # Helper to get first/last activity id in a milestone (within a segment)
    def first_last(seg: str, ms: str) -> Tuple[str, str]:
        idxs = seg_ms_to_indices[seg][ms]
        first_id = str(real_rows[idxs[0]][i_id]).strip()
        last_id = str(real_rows[idxs[-1]][i_id]).strip()
        return first_id, last_id

    # 2) Within each segment: connect milestones in CORE_ORDER (technical ladder)
    #    Additionally, ensure ancillaries are anchored after surface if both exist.
    for seg, ms_map in seg_ms_to_indices.items():
        by_cat: Dict[str, List[str]] = {cat: [] for cat in CORE_ORDER}

        for ms in ms_map.keys():
            cat = seg_ms_cat.get((seg, ms), "ignore")
            if cat in by_cat:
                by_cat[cat].append(ms)

        for cat in CORE_ORDER:
            by_cat[cat].sort()

        previous_last_ids: List[str] = []

        def connect_prev_to_first(prev_last_ids: List[str], next_first_id: str):
            for pl in prev_last_ids:
                edges.add((pl, next_first_id))

        ordered_present = [cat for cat in CORE_ORDER if by_cat.get(cat)]

        for cat in ordered_present:
            milestones = by_cat[cat]
            if not milestones:
                continue

            f0, l0 = first_last(seg, milestones[0])
            if previous_last_ids:
                connect_prev_to_first(previous_last_ids, f0)

            # chain multiple milestones within same category (rare)
            for j in range(len(milestones) - 1):
                _, lj = first_last(seg, milestones[j])
                fn, _ = first_last(seg, milestones[j + 1])
                edges.add((lj, fn))

            _, last_in_cat = first_last(seg, milestones[-1])
            previous_last_ids = [last_in_cat]

        # Anchor ancillaries to surface if present
        if by_cat["surface"] and by_cat["ancillary"]:
            _, surface_last = first_last(seg, by_cat["surface"][-1])
            for ams in by_cat["ancillary"]:
                ancillary_first, _ = first_last(seg, ams)
                edges.add((surface_last, ancillary_first))

    # 3) Between segments: SERIES-by-segment for base/binder/surface
    segments = sorted(seg_ms_to_indices.keys(), key=_segment_key)

    for cat in SERIES_CATEGORIES:
        for i in range(len(segments) - 1):
            s_prev = segments[i]
            s_next = segments[i + 1]

            prev_ms = [ms for ms in seg_ms_to_indices[s_prev].keys() if seg_ms_cat.get((s_prev, ms)) == cat]
            next_ms = [ms for ms in seg_ms_to_indices[s_next].keys() if seg_ms_cat.get((s_next, ms)) == cat]
            if not prev_ms or not next_ms:
                continue

            prev_ms.sort()
            next_ms.sort()

            _, prev_last = first_last(s_prev, prev_ms[-1])
            next_first, _ = first_last(s_next, next_ms[0])
            edges.add((prev_last, next_first))

    # Compute predecessors for each real activity
    all_real_ids = [str(r[i_id]).strip() for r in real_rows]
    preds: Dict[str, Set[str]] = {aid: set() for aid in all_real_ids}
    succs: Dict[str, Set[str]] = {aid: set() for aid in all_real_ids}

    for u, v in edges:
        if u in preds and v in preds:
            preds[v].add(u)
            succs[u].add(v)

    # Add SUPER_START / SUPER_FINISH behavior if nodes exist in input
    if has_super_start:
        for aid in all_real_ids:
            if len(preds[aid]) == 0:
                preds[aid].add("SUPER_START")

    if has_super_finish:
        for aid in all_real_ids:
            if len(succs[aid]) == 0:
                # we don't store successors in output table, but we keep graph consistent
                succs[aid].add("SUPER_FINISH")

    # Build dependency table rows (include super nodes as pass-through rows)
    out_headers = ["Phase number", "Milestone name", "Activity ID", "Activity name", "Predecessors (Activity IDs)"]

    out_rows: List[List[str]] = []

    # Keep original order for readability; add predecessors if row is real activity
    for r in base_rows:
        aid = str(r[i_id]).strip()

        if aid in ("SUPER_START", "SUPER_FINISH"):
            out_rows.append([
                str(r[i_phase]).strip(),
                str(r[i_mstone]).strip(),
                aid,
                str(r[i_name]).strip(),
                "",
            ])
            continue

        p = sorted(preds.get(aid, set()), key=lambda x: (x != "SUPER_START", x))
        out_rows.append([
            str(r[i_phase]).strip(),
            str(r[i_mstone]).strip(),
            aid,
            str(r[i_name]).strip(),
            ", ".join(p),
        ])

    return out_headers, out_rows


# -----------------------------
# CrewAI tool entrypoint
# -----------------------------
@tool("build_dependencies_by_milestone")
def build_dependencies_by_milestone() -> str:
    """
    CrewAI tool entrypoint.
    Reads output/project_activities_phased.md and inputs/road_requirements.json,
    then writes project_dependencies.md to the same OUTPUT_DIR pattern used in phase_by_length.py.
    """
    _run_dependency_build()
    return "Dependencies complete: wrote project_dependencies.md"


def _run_dependency_build():
    ap = argparse.ArgumentParser(description="Generate dependencies from project_activities_phased.md.")
    ap.add_argument("--input", default="output/project_activities_phased.md")
    ap.add_argument("--requirements", default="inputs/road_requirements.json")
    args = ap.parse_args([])  # IMPORTANT: no CLI args when called from CrewAI

    # Resolve input path like phase_by_length
    input_arg = Path(args.input)
    in_path = input_arg if input_arg.is_absolute() else (PROJECT_ROOT / input_arg)
    if not in_path.exists():
        raise FileNotFoundError(f"Input file not found: {in_path}")

    md = in_path.read_text(encoding="utf-8")
    headers, rows = parse_md_table(md)

    # Resolve requirements path like phase_by_length
    req_arg = Path(args.requirements)
    req_path = req_arg if req_arg.is_absolute() else (PROJECT_ROOT_required / req_arg)
    if not req_path.exists():
        raise FileNotFoundError(f"Requirements file not found: {req_path}")

    with req_path.open("r", encoding="utf-8") as f:
        requirements = json.load(f)

    ancillary_selected = requirements.get("ancillary_works", None)
    if ancillary_selected is not None and not isinstance(ancillary_selected, list):
        raise ValueError("road_requirements.json['ancillary_works'] must be a list if provided.")

    out_headers, out_rows = build_dependency_rows(headers, rows, ancillary_selected=ancillary_selected)

    out_md = render_md_table(out_headers, out_rows)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / "project_dependencies.md"
    out_path.write_text(out_md, encoding="utf-8")

    print(f"✅ Read:  {in_path}")
    print(f"🧩 ancillary_works={ancillary_selected}")
    print(f"🧾 Rows: activities={len(rows)} -> dependencies={len(out_rows)}")
    print(f"✅ Wrote: {out_path}")
