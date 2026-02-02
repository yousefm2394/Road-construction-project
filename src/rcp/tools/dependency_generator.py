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

def _phase_index_from_phase_number(phase_number: str) -> int:
    """
    Extract phase index from Phase number column, e.g.:
      'S01-P3' -> 3
    """
    m = re.search(r"-P(\d+)$", (phase_number or "").strip())
    return int(m.group(1)) if m else 10**9


def _pnum_from_activity_id(activity_id: str) -> int:
    """
    Extract P number from Activity ID, e.g.:
      'S01-P4-A02' -> 4
    """
    m = re.search(r"-P(\d+)-", (activity_id or "").strip())
    return int(m.group(1)) if m else 10**9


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

    def add_edge(u: str, v: str):
        su = _segment_from_activity_id(u)
        sv = _segment_from_activity_id(v)
        if su and sv and su == sv:
            if _pnum_from_activity_id(u) > _pnum_from_activity_id(v):
                return  # prevent backward edges
        edges.add((u, v))


    # 1) Within each milestone: chain activities by A-order
    for seg, ms_map in seg_ms_to_indices.items():
        for ms, idxs in ms_map.items():
            for j in range(len(idxs) - 1):
                u = str(real_rows[idxs[j]][i_id]).strip()
                v = str(real_rows[idxs[j + 1]][i_id]).strip()
                edges.add((u, v))

    # 1.5) Phase-to-phase backbone within each segment
    seg_phase_to_indices: Dict[str, Dict[str, List[int]]] = {}

    for ri, r in enumerate(real_rows):
        aid = str(r[i_id]).strip()
        seg = _segment_from_activity_id(aid)
        ph = str(r[i_phase]).strip()
        seg_phase_to_indices.setdefault(seg, {}).setdefault(ph, []).append(ri)

    for seg, ph_map in seg_phase_to_indices.items():
        for ph, idxs in ph_map.items():
            idxs.sort(key=lambda k: _activity_seq_key(str(real_rows[k][i_id]).strip()))

        ordered_phases = sorted(ph_map.keys(), key=_phase_index_from_phase_number)

        for j in range(len(ordered_phases) - 1):
            ph_a = ordered_phases[j]
            ph_b = ordered_phases[j + 1]
            last_a = str(real_rows[ph_map[ph_a][-1]][i_id]).strip()
            first_b = str(real_rows[ph_map[ph_b][0]][i_id]).strip()
            add_edge(last_a, first_b)


    # Helper to get first/last activity id in a milestone (within a segment)
    
        # Compute a reliable phase-order key for each (segment, milestone)
    # using the Phase number column (Sxx-Py)
    ms_phase_key: Dict[Tuple[str, str], int] = {}

    for seg, ms_map in seg_ms_to_indices.items():
        for ms, idxs in ms_map.items():
            phase_indices = []
            for k in idxs:
                phase_str = str(real_rows[k][i_phase]).strip()
                phase_indices.append(_phase_index_from_phase_number(phase_str))
            ms_phase_key[(seg, ms)] = min(phase_indices) if phase_indices else 10**9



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
            by_cat[cat].sort(key=lambda ms: ms_phase_key.get((seg, ms), 10**9))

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

            prev_ms.sort(key=lambda ms: ms_phase_key.get((s_prev, ms), 10**9))
            next_ms.sort(key=lambda ms: ms_phase_key.get((s_next, ms), 10**9))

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
        preds["SUPER_FINISH"] = set()
        succs["SUPER_FINISH"] = set()

        for aid in all_real_ids:
            if len(succs[aid]) == 0:
                # we don't store successors in output table, but we keep graph consistent
                succs[aid].add("SUPER_FINISH")
                preds["SUPER_FINISH"].add(aid)
                edges.add((aid, "SUPER_FINISH"))

    # Build dependency table rows (include super nodes as pass-through rows)
    out_headers = ["Phase number", "Milestone name", "Activity ID", "Activity name", "Predecessors (Activity IDs)"]

    out_rows: List[List[str]] = []

    # Keep original order for readability; add predecessors if row is real activity
    for r in base_rows:
        aid = str(r[i_id]).strip()

        if aid in ("SUPER_START", "SUPER_FINISH"):
            p = sorted(preds.get(aid, set()), key=lambda x: (x != "SUPER_START", x))
            out_rows.append([
                str(r[i_phase]).strip(),
                str(r[i_mstone]).strip(),
                aid,
                str(r[i_name]).strip(),
                ", ".join(p),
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


def main() -> int:
    """
    Standalone runner to generate output/project_dependencies.md from
    output/project_activities_phased.md.

    Usage:
      python -m rcp.tools.dependency_generator
      OR
      python src/rcp/tools/dependency_generator.py

    Optional args:
      --activities-md  Path to phased activities table
      --road-json      Path to road requirements JSON (for ancillary_works)
      --out-md         Output dependency table path
      --no-ancillaries Ignore ancillary_works even if present in JSON
    """
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description="Generate dependency table from phased activities markdown table.")
    parser.add_argument(
        "--activities-md",
        type=str,
        default="output/project_activities_phased.md",
        help="Path to phased activities markdown file.",
    )
    parser.add_argument(
        "--road-json",
        type=str,
        default="src/rcp/inputs/road_requirements.json",
        help="Path to road requirements JSON (used to read ancillary_works).",
    )
    parser.add_argument(
        "--out-md",
        type=str,
        default="output/project_dependencies.md",
        help="Where to write the dependency markdown table.",
    )
    parser.add_argument(
        "--no-ancillaries",
        action="store_true",
        help="Ignore ancillary_works even if present in road requirements JSON.",
    )

    args = parser.parse_args()

    activities_path = Path(args.activities_md)
    if not activities_path.exists():
        raise FileNotFoundError(f"Activities markdown not found: {activities_path}")

    # Read ancillary works (optional)
    ancillary_selected = None
    road_path = Path(args.road_json)
    if road_path.exists() and not args.no_ancillaries:
        try:
            intake = json.loads(road_path.read_text(encoding="utf-8"))
            ancillary_selected = intake.get("ancillary_works", []) or []
        except Exception:
            ancillary_selected = None

    md = activities_path.read_text(encoding="utf-8")
    headers, rows = parse_md_table(md)

    out_headers, dep_rows = build_dependency_rows(headers, rows, ancillary_selected)

    out_headers = [
        "Phase number",
        "Milestone name",
        "Activity ID",
        "Activity name",
        "Predecessors (Activity IDs)",
    ]

    out_md = render_md_table(out_headers, dep_rows)

    out_path = Path(args.out_md)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(out_md, encoding="utf-8")

    print(f"Wrote: {out_path}")
    print(f"Activities: {activities_path}")
    if ancillary_selected is None:
        print("Ancillaries: (none/ignored)")
    else:
        print(f"Ancillaries: {ancillary_selected}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
