#!/usr/bin/env python3
"""
phase_by_length.py

Reads output/project_activities.md (a markdown table) and replicates it by road segments
based on length_km (ceil to next integer). Updates:
1) Phase number -> "Sxx-P{phase}" (segment number + original phase/milestone number)
2) Activity ID  -> "Sxx-P{phase}-A{nn}"

For now: SUPER_START and SUPER_FINISH ARE repeated per segment (as requested).
Next step (after you confirm it runs): we’ll de-duplicate dummy nodes globally.

Input table example is in /mnt/data/project_activities.md :contentReference[oaicite:0]{index=0}
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path
from typing import List, Tuple
import json
import os
from crewai.tools import tool


PROJECT_ROOT = Path(__file__).resolve().parents[3]
PROJECT_ROOT_required = Path(__file__).resolve().parents[1]
OUTPUT_CLI = PROJECT_ROOT / "output"
OUTPUT_GRADIO = PROJECT_ROOT / "src" / "rcp" / "output"

USE_GRADIO = os.getenv("RCP_MODE") == "gradio"
OUTPUT_DIR = OUTPUT_GRADIO if USE_GRADIO else OUTPUT_CLI

def segments_from_length_km(length_km: float) -> int:
    """5.0 -> 5, 5.6 -> 6"""
    if length_km is None:
        raise ValueError("length_km is required.")
    if length_km <= 0:
        raise ValueError(f"length_km must be > 0, got {length_km}")
    return int(math.ceil(length_km))


def parse_md_table(md: str) -> Tuple[List[str], List[List[str]]]:
    """
    Parses a simple markdown table.
    Returns (headers, rows) where headers is list[str] and rows is list[list[str]].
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
    sep_line = lines[start + 1]

    # Now continue parsing rows starting from lines[start+2]
    data_lines = lines[start + 2:]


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


def build_segmented_rows(
    headers: List[str],
    base_rows: List[List[str]],
    n_segments: int,
) -> List[List[str]]:
    """
    Expected columns (by name):
      Phase number | Milestone name | Activity ID | Activity name
    Extra columns are preserved but not modified.

    Output:
      Phase number: "Sxx-P{orig_phase}"
      Milestone name: "{orig_milestone} (Sxx)"
      Activity ID: "Sxx-P{orig_phase}-A{orig_A}"
      Activity name: unchanged
    """
    # Map column indices (robust to exact header casing/spaces)
    def idx(col_name: str) -> int:
        for i, h in enumerate(headers):
            if h.strip().lower() == col_name.strip().lower():
                return i
        raise ValueError(f"Required column not found: {col_name!r}. Headers={headers!r}")

    i_phase = idx("Phase number")
    i_mstone = idx("Milestone name")
    i_id = idx("Activity ID")
    # activity name exists in your sample; we don’t need index unless you want to tweak it later

    out_rows: List[List[str]] = []

    for seg_i in range(1, n_segments + 1):
        seg = f"S{seg_i:02d}"

        for r in base_rows:
            rr = r.copy()
        
            if rr[i_id].endswith("-A00") or rr[i_id].endswith("-A99") or rr[i_mstone].strip().upper() in {"SUPER_START", "SUPER_FINISH"}:
                continue


            # Parse original phase as string (e.g., "1", "10")
            orig_phase = str(rr[i_phase]).strip()

            # Parse original activity id like "P1-A01"
            orig_id = str(rr[i_id]).strip()
            if "-A" not in orig_id or not orig_id.startswith("P"):
                raise ValueError(
                    f"Unexpected Activity ID format {orig_id!r}. Expected like 'P1-A01'."
                )
            # Extract the A-part (everything after last "-A")
            a_part = orig_id.split("-A", 1)[1]  # e.g. "01", "00", "99"
            a_part = a_part.strip()
            if not a_part.isdigit():
                raise ValueError(f"Unexpected A-part in Activity ID {orig_id!r}: {a_part!r}")

            # 1) Phase number shows segment number then milestone (phase) number
            rr[i_phase] = f"{seg}-P{orig_phase}"

            # (Optional) make milestone visually segment-specific
            rr[i_mstone] = f"{rr[i_mstone]} ({seg})"

            # 2) Activity ID format: S01-P1-A01
            rr[i_id] = f"{seg}-P{orig_phase}-A{a_part.zfill(2)}"

            out_rows.append(rr)

    return out_rows

def build_segmented_resources_rows(
    headers: List[str],
    base_rows: List[List[str]],
    n_segments: int,
) -> List[List[str]]:
    """
    Resources table columns are preserved exactly.
    We only rewrite:
      - Phase number -> "Sxx-P{orig_phase}"
      - Milestone name -> "{orig_milestone} ({Sxx})"  (optional but consistent with activities tool)
      - Activity ID -> "Sxx-P{orig_phase}-A{nn}"
    SUPER_START and SUPER_FINISH are output once globally.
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

    # Separate super nodes from normal activities (based on Activity name)
    super_start_rows = [r for r in base_rows if str(r[i_name]).strip() == "SUPER_START"]
    super_finish_rows = [r for r in base_rows if str(r[i_name]).strip() == "SUPER_FINISH"]
    normal_rows = [r for r in base_rows if str(r[i_name]).strip() not in ("SUPER_START", "SUPER_FINISH")]

    def make_global_super_row(kind: str) -> List[str]:
        # kind: "SUPER_START" or "SUPER_FINISH"
        rr = ["N/A"] * len(headers)
        rr[i_phase] = "0" if kind == "SUPER_START" else "999"
        rr[i_mstone] = "Project Start" if kind == "SUPER_START" else "Project Finish"
        rr[i_id] = kind
        rr[i_name] = kind
        return rr

    out_rows: List[List[str]] = []

    # Add global SUPER_START once
    if super_start_rows:
        # If you prefer to keep the same “N/A” patterns the agent produced, use its row as a base.
        # But we still force the global IDs to match the activities_phased style.
        rr = super_start_rows[0].copy()
        rr[i_phase] = "0"
        rr[i_mstone] = "Project Start"
        rr[i_id] = "SUPER_START"
        rr[i_name] = "SUPER_START"
        out_rows.append(rr)
    else:
        out_rows.append(make_global_super_row("SUPER_START"))

    # Replicate normal rows per segment
    for seg_i in range(1, n_segments + 1):
        seg = f"S{seg_i:02d}"

        for r in normal_rows:
            rr = r.copy()

            orig_phase = str(rr[i_phase]).strip()  # e.g. "1"
            orig_id = str(rr[i_id]).strip()        # e.g. "P1-A01"

            if "-A" not in orig_id or not orig_id.startswith("P"):
                raise ValueError(f"Unexpected Activity ID format {orig_id!r}. Expected like 'P1-A01'.")

            a_part = orig_id.split("-A", 1)[1].strip()  # "01"
            if not a_part.isdigit():
                raise ValueError(f"Unexpected A-part in Activity ID {orig_id!r}: {a_part!r}")

            rr[i_phase] = f"{seg}-P{orig_phase}"
            rr[i_mstone] = f"{rr[i_mstone]} ({seg})"
            rr[i_id] = f"{seg}-P{orig_phase}-A{a_part.zfill(2)}"

            out_rows.append(rr)

    # Add global SUPER_FINISH once
    if super_finish_rows:
        rr = super_finish_rows[0].copy()
        rr[i_phase] = "999"
        rr[i_mstone] = "Project Finish"
        rr[i_id] = "SUPER_FINISH"
        rr[i_name] = "SUPER_FINISH"
        out_rows.append(rr)
    else:
        out_rows.append(make_global_super_row("SUPER_FINISH"))

    return out_rows

def build_segmented_materials_rows(
    headers: List[str],
    base_rows: List[List[str]],
    n_segments: int,
) -> List[List[str]]:
    """
    Materials table columns are preserved exactly.
    We rewrite:
      - Phase number -> "Sxx-P{orig_phase}"
      - Milestone name -> "{orig_milestone} ({Sxx})"
      - Activity ID -> "Sxx-P{orig_phase}-A{nn}"
    SUPER_START and SUPER_FINISH are output once globally.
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

    # Separate super nodes from normal activities (based on Activity name)
    super_start_rows = [r for r in base_rows if str(r[i_name]).strip() == "SUPER_START"]
    super_finish_rows = [r for r in base_rows if str(r[i_name]).strip() == "SUPER_FINISH"]
    normal_rows = [r for r in base_rows if str(r[i_name]).strip() not in ("SUPER_START", "SUPER_FINISH")]

    def make_global_super_row(kind: str) -> List[str]:
        rr = ["N/A"] * len(headers)
        rr[i_phase] = "0" if kind == "SUPER_START" else "999"
        rr[i_mstone] = "Project Start" if kind == "SUPER_START" else "Project Finish"
        rr[i_id] = kind
        rr[i_name] = kind
        return rr

    out_rows: List[List[str]] = []

    # Add global SUPER_START once
    if super_start_rows:
        rr = super_start_rows[0].copy()
        rr[i_phase] = "0"
        rr[i_mstone] = "Project Start"
        rr[i_id] = "SUPER_START"
        rr[i_name] = "SUPER_START"
        out_rows.append(rr)
    else:
        out_rows.append(make_global_super_row("SUPER_START"))

    # Replicate normal rows per segment
    for seg_i in range(1, n_segments + 1):
        seg = f"S{seg_i:02d}"

        for r in normal_rows:
            rr = r.copy()

            orig_phase = str(rr[i_phase]).strip()  # e.g. "1"
            orig_id = str(rr[i_id]).strip()        # e.g. "P1-A01"

            if "-A" not in orig_id or not orig_id.startswith("P"):
                raise ValueError(f"Unexpected Activity ID format {orig_id!r}. Expected like 'P1-A01'.")

            a_part = orig_id.split("-A", 1)[1].strip()  # "01"
            if not a_part.isdigit():
                raise ValueError(f"Unexpected A-part in Activity ID {orig_id!r}: {a_part!r}")

            rr[i_phase] = f"{seg}-P{orig_phase}"
            rr[i_mstone] = f"{rr[i_mstone]} ({seg})"
            rr[i_id] = f"{seg}-P{orig_phase}-A{a_part.zfill(2)}"

            out_rows.append(rr)

    # Add global SUPER_FINISH once
    if super_finish_rows:
        rr = super_finish_rows[0].copy()
        rr[i_phase] = "999"
        rr[i_mstone] = "Project Finish"
        rr[i_id] = "SUPER_FINISH"
        rr[i_name] = "SUPER_FINISH"
        out_rows.append(rr)
    else:
        out_rows.append(make_global_super_row("SUPER_FINISH"))

    return out_rows



@tool("phase_activities_by_length")
def phase_activities_by_length() -> str:
    """
    CrewAI tool entrypoint.
    Runs the deterministic phasing logic and writes output/project_activities_phased.md.
    """
    _run_phasing()
    return "Phasing complete: wrote project_activities_phased.md"


def _run_phasing():
    ap = argparse.ArgumentParser(description="Replicate project_activities.md by road segments.")
    ap.add_argument(
        "--input",
        default="output/project_activities.md",
        help="Path to input markdown table (default: output/project_activities.md)",
    )
    ap.add_argument(
        "--requirements",
        default="inputs/road_requirements.json",
        help="Path to road_requirements.json containing length_km.",
    )
    args = ap.parse_args([])  # IMPORTANT: no CLI args when called from CrewAI

    input_arg = Path(args.input)
    in_path = input_arg if input_arg.is_absolute() else (PROJECT_ROOT / input_arg)
    if not in_path.exists():
        raise FileNotFoundError(f"Input file not found: {in_path}")

    md = in_path.read_text(encoding="utf-8")
    headers, base_rows = parse_md_table(md)

    req_arg = Path(args.requirements)
    req_path = req_arg if req_arg.is_absolute() else (PROJECT_ROOT_required / req_arg)
    if not req_path.exists():
        raise FileNotFoundError(f"Requirements file not found: {req_path}")

    with req_path.open("r", encoding="utf-8") as f:
        requirements = json.load(f)

    if "length_km" not in requirements:
        raise KeyError("length_km not found in road_requirements.json")

    length_km = float(requirements["length_km"])
    n_segments = segments_from_length_km(length_km)

    segmented_rows = build_segmented_rows(headers, base_rows, n_segments)

        # --- Add ONE global SUPER_START and SUPER_FINISH (not per segment) ---
    def _idx(name: str) -> int:
        for i, h in enumerate(headers):
            if h.strip().lower() == name.strip().lower():
                return i
        raise ValueError(f"Missing required column: {name}")

    i_phase = _idx("Phase number")
    i_mstone = _idx("Milestone name")
    i_id = _idx("Activity ID")
    i_name = _idx("Activity name")

    # Build global start row (placed at very top)
    start_row = [""] * len(headers)
    start_row[i_phase] = "0"
    start_row[i_mstone] = "Project Start"
    start_row[i_id] = "SUPER_START"
    start_row[i_name] = "SUPER_START"

    # Build global finish row (placed at very bottom)
    finish_row = [""] * len(headers)
    finish_row[i_phase] = "999"
    finish_row[i_mstone] = "Project Finish"
    finish_row[i_id] = "SUPER_FINISH"
    finish_row[i_name] = "SUPER_FINISH"

    segmented_rows = [start_row] + segmented_rows + [finish_row]


    out_md = render_md_table(headers, segmented_rows)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / "project_activities_phased.md"
    out_path.write_text(out_md, encoding="utf-8")

    print(f"✅ Read:  {in_path}")
    print(f"📏 length_km={length_km} -> segments={n_segments}")
    print(f"🧾 Rows: base={len(base_rows)} -> segmented={len(segmented_rows)}")
    print(f"✅ Wrote: {out_path}")


@tool("phase_resources_by_length")
def phase_resources_by_length() -> str:
    """
    Replicates output/project_activity_resources.md by road segments based on length_km
    and writes output/project_activity_resources_phased.md
    """
    _run_resources_phasing()
    return "Resources phasing complete: wrote project_activity_resources_phased.md"


def _run_resources_phasing():
    ap = argparse.ArgumentParser(description="Replicate project_activity_resources.md by road segments.")
    ap.add_argument("--input", default="output/project_activity_resources.md")
    ap.add_argument("--requirements", default="inputs/road_requirements.json")
    args = ap.parse_args([])  # IMPORTANT: no CLI args when called from CrewAI

    input_arg = Path(args.input)
    in_path = input_arg if input_arg.is_absolute() else (PROJECT_ROOT / input_arg)
    if not in_path.exists():
        raise FileNotFoundError(f"Input file not found: {in_path}")

    md = in_path.read_text(encoding="utf-8")
    headers, base_rows = parse_md_table(md)

    req_arg = Path(args.requirements)
    req_path = req_arg if req_arg.is_absolute() else (PROJECT_ROOT_required / req_arg)
    if not req_path.exists():
        raise FileNotFoundError(f"Requirements file not found: {req_path}")

    with req_path.open("r", encoding="utf-8") as f:
        requirements = json.load(f)

    if "length_km" not in requirements:
        raise KeyError("length_km not found in road_requirements.json")

    length_km = float(requirements["length_km"])
    n_segments = segments_from_length_km(length_km)

    segmented_rows = build_segmented_resources_rows(headers, base_rows, n_segments)
    out_md = render_md_table(headers, segmented_rows)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / "project_activity_resources_phased.md"
    out_path.write_text(out_md, encoding="utf-8")

    print(f"✅ Read:  {in_path}")
    print(f"📏 length_km={length_km} -> segments={n_segments}")
    print(f"🧾 Rows: base={len(base_rows)} -> phased={len(segmented_rows)}")
    print(f"✅ Wrote: {out_path}")


@tool("phase_materials_by_length")
def phase_materials_by_length() -> str:
    """
    Replicates output/project_activity_materials.md by road segments based on length_km
    and writes output/project_activity_materials_phased.md
    """
    _run_materials_phasing()
    return "Materials phasing complete: wrote project_activity_materials_phased.md"


def _run_materials_phasing():
    ap = argparse.ArgumentParser(description="Replicate project_activity_materials.md by road segments.")
    ap.add_argument("--input", default="output/project_activity_materials.md")
    ap.add_argument("--requirements", default="inputs/road_requirements.json")
    args = ap.parse_args([])  # IMPORTANT: no CLI args when called from CrewAI

    input_arg = Path(args.input)
    in_path = input_arg if input_arg.is_absolute() else (PROJECT_ROOT / input_arg)
    if not in_path.exists():
        raise FileNotFoundError(f"Input file not found: {in_path}")

    md = in_path.read_text(encoding="utf-8")
    headers, base_rows = parse_md_table(md)

    req_arg = Path(args.requirements)
    req_path = req_arg if req_arg.is_absolute() else (PROJECT_ROOT_required / req_arg)
    if not req_path.exists():
        raise FileNotFoundError(f"Requirements file not found: {req_path}")

    with req_path.open("r", encoding="utf-8") as f:
        requirements = json.load(f)

    if "length_km" not in requirements:
        raise KeyError("length_km not found in road_requirements.json")

    length_km = float(requirements["length_km"])
    n_segments = segments_from_length_km(length_km)

    segmented_rows = build_segmented_materials_rows(headers, base_rows, n_segments)
    out_md = render_md_table(headers, segmented_rows)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / "project_activity_materials_phased.md"
    out_path.write_text(out_md, encoding="utf-8")

    print(f"✅ Read:  {in_path}")
    print(f"📏 length_km={length_km} -> segments={n_segments}")
    print(f"🧾 Rows: base={len(base_rows)} -> phased={len(segmented_rows)}")
    print(f"✅ Wrote: {out_path}")

@tool("phase_duration_by_length")
def phase_duration_by_length() -> str:
    """
    Replicates output/project_activity_durations.md by road segments based on length_km
    (ceil to next integer) and writes output/project_activity_durations_phased.md.

    - Excludes SUPER_START and SUPER_FINISH rows (does NOT output them).
    - Preserves all columns (including Duration (days)) exactly; only rewrites:
        * Phase number  -> "Sxx-P{orig_phase}"
        * Milestone name -> "{orig_milestone} ({Sxx})"
        * Activity ID   -> "Sxx-P{orig_phase}-A{nn}"
    """
    import argparse
    import json
    import math
    from pathlib import Path

    # Uses the same globals/helpers already defined in phase_by_length.py:
    #   PROJECT_ROOT, PROJECT_ROOT_required, OUTPUT_DIR,
    #   parse_md_table, render_md_table, segments_from_length_km
    # (pattern consistent with phase_materials_by_length / phase_resources_by_length) :contentReference[oaicite:0]{index=0}

    def _run_duration_phasing():
        ap = argparse.ArgumentParser(
            description="Replicate project_activity_durations.md by road segments."
        )
        ap.add_argument("--input", default="output/project_activity_durations.md")
        ap.add_argument("--requirements", default="inputs/road_requirements.json")
        args = ap.parse_args([])  # IMPORTANT: no CLI args when called from CrewAI

        input_arg = Path(args.input)
        in_path = input_arg if input_arg.is_absolute() else (PROJECT_ROOT / input_arg)
        if not in_path.exists():
            raise FileNotFoundError(f"Input file not found: {in_path}")

        md = in_path.read_text(encoding="utf-8")
        headers, base_rows = parse_md_table(md)

        req_arg = Path(args.requirements)
        req_path = req_arg if req_arg.is_absolute() else (PROJECT_ROOT_required / req_arg)
        if not req_path.exists():
            raise FileNotFoundError(f"Requirements file not found: {req_path}")

        with req_path.open("r", encoding="utf-8") as f:
            requirements = json.load(f)

        if "length_km" not in requirements:
            raise KeyError("length_km not found in road_requirements.json")

        length_km = float(requirements["length_km"])
        n_segments = segments_from_length_km(length_km)  # ceil

        def idx(col_name: str) -> int:
            for i, h in enumerate(headers):
                if h.strip().lower() == col_name.strip().lower():
                    return i
            raise ValueError(f"Required column not found: {col_name!r}. Headers={headers!r}")

        i_phase = idx("Phase number")
        i_mstone = idx("Milestone name")
        i_id = idx("Activity ID")
        i_name = idx("Activity name")

        # # 1) Remove dummies completely (as requested)
        # normal_rows = [
        #     r for r in base_rows
        #     if str(r[i_name]).strip() not in ("SUPER_START", "SUPER_FINISH")
        #     and str(r[i_id]).strip() not in ("SUPER_START", "SUPER_FINISH")
        # ]

        # 1) Extract dummies (keep them global, not replicated)
        super_start_rows = [
            r for r in base_rows
            if str(r[i_name]).strip() == "SUPER_START" or str(r[i_id]).strip() == "SUPER_START"
            or str(r[i_id]).strip().endswith("-A00")
        ]
        super_finish_rows = [
            r for r in base_rows
            if str(r[i_name]).strip() == "SUPER_FINISH" or str(r[i_id]).strip() == "SUPER_FINISH"
            or str(r[i_id]).strip().endswith("-A99")
        ]

        normal_rows = [
            r for r in base_rows
            if r not in super_start_rows and r not in super_finish_rows
        ]


        out_rows = []

        # 2) Replicate per segment, rewriting Phase/Milestone/ID only
        for seg_i in range(1, n_segments + 1):
            seg = f"S{seg_i:02d}"

            for r in normal_rows:
                rr = r.copy()

                orig_phase = str(rr[i_phase]).strip()   # expected: "1" (or similar)
                orig_id = str(rr[i_id]).strip()         # expected: "P1-A01"

                # Expect format like P1-A01 (same assumption used in phase_by_length.py)
                if "-A" not in orig_id or not orig_id.startswith("P"):
                    raise ValueError(
                        f"Unexpected Activity ID format {orig_id!r}. Expected like 'P1-A01'."
                    )

                a_part = orig_id.split("-A", 1)[1].strip()  # "01"
                if not a_part.isdigit():
                    raise ValueError(f"Unexpected A-part in Activity ID {orig_id!r}: {a_part!r}")

                rr[i_phase] = f"{seg}-P{orig_phase}"
                rr[i_mstone] = f"{rr[i_mstone]} ({seg})"
                rr[i_id] = f"{seg}-P{orig_phase}-A{a_part.zfill(2)}"

                out_rows.append(rr)
        
        # Force global SUPER_START row fields (match other phasing tools)
        if super_start_rows:
            rr = super_start_rows[0]
            rr[i_phase] = "0"
            rr[i_mstone] = "Project Start"
            rr[i_id] = "SUPER_START"
            rr[i_name] = "SUPER_START"
            i_dur = idx("Duration (days)")
            rr[i_dur] = ""   # or "" if you prefer empty

        # Force global SUPER_FINISH row fields (match other phasing tools)
        if super_finish_rows:
            rr = super_finish_rows[0]
            rr[i_phase] = "999"
            rr[i_mstone] = "Project Finish"
            rr[i_id] = "SUPER_FINISH"
            rr[i_name] = "SUPER_FINISH"
            i_dur = idx("Duration (days)")
            rr[i_dur] = ""   # or "" if you prefer empty

        out_rows = super_start_rows + out_rows + super_finish_rows
        out_md = render_md_table(headers, out_rows)
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        out_path = OUTPUT_DIR / "project_activity_durations_phased.md"
        out_path.write_text(out_md, encoding="utf-8")

        print(f"✅ Read:  {in_path}")
        print(f"📏 length_km={length_km} -> segments={n_segments}")
        print(f"🧾 Rows: base={len(base_rows)} (normal={len(normal_rows)}) -> phased={len(out_rows)}")
        print(f"✅ Wrote: {out_path}")

    _run_duration_phasing()
    return "Duration phasing complete: wrote project_activity_durations_phased.md"


def main():
    # CLI entrypoint (keeps your old behavior when running the script directly)
    ap = argparse.ArgumentParser(description="Replicate project_activities.md by road segments.")
    ap.add_argument("--input", default="output/project_activities.md")
    ap.add_argument("--requirements", default="inputs/road_requirements.json")
    args = ap.parse_args()

    # Run with real CLI args
    # (reuse same logic but without the parse_args([]) trick)
    input_arg = Path(args.input)
    in_path = input_arg if input_arg.is_absolute() else (PROJECT_ROOT / input_arg)

    md = in_path.read_text(encoding="utf-8")
    headers, base_rows = parse_md_table(md)

    req_arg = Path(args.requirements)
    req_path = req_arg if req_arg.is_absolute() else (PROJECT_ROOT_required / req_arg)

    with req_path.open("r", encoding="utf-8") as f:
        requirements = json.load(f)

    length_km = float(requirements["length_km"])
    n_segments = segments_from_length_km(length_km)

    segmented_rows = build_segmented_rows(headers, base_rows, n_segments)
    out_md = render_md_table(headers, segmented_rows)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / "project_activities_phased.md"
    out_path.write_text(out_md, encoding="utf-8")

    print(f"✅ Wrote: {out_path}")

def main():
    # CLI entrypoint: phase ONLY the activity durations table
    ap = argparse.ArgumentParser(
        description="Replicate project_activity_durations.md by road segments."
    )
    ap.add_argument(
        "--input",
        default="output/project_activity_durations.md"
    )
    ap.add_argument(
        "--requirements",
        default="inputs/road_requirements.json"
    )
    args = ap.parse_args()

    # Resolve input path
    input_arg = Path(args.input)
    in_path = input_arg if input_arg.is_absolute() else (PROJECT_ROOT / input_arg)

    md = in_path.read_text(encoding="utf-8")
    headers, base_rows = parse_md_table(md)

    # Load road requirements
    req_arg = Path(args.requirements)
    req_path = req_arg if req_arg.is_absolute() else (PROJECT_ROOT_required / req_arg)

    with req_path.open("r", encoding="utf-8") as f:
        requirements = json.load(f)

    length_km = float(requirements["length_km"])
    n_segments = segments_from_length_km(length_km)

    # # 🔹 Exclude dummy activities
    # def is_dummy(row):
    #     name = row[headers.index("Activity name")].strip()
    #     aid = row[headers.index("Activity ID")].strip()
    #     return name in ("SUPER_START", "SUPER_FINISH") or aid in ("SUPER_START", "SUPER_FINISH")

    # base_rows = [r for r in base_rows if not is_dummy(r)]

    # 🔹 Reuse your existing segmentation logic
    segmented_rows = build_segmented_rows(headers, base_rows, n_segments)

    out_md = render_md_table(headers, segmented_rows)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUTPUT_DIR / "project_activity_durations_phased.md"
    out_path.write_text(out_md, encoding="utf-8")

    print(f"✅ Duration phasing complete")
    print(f"📏 length_km = {length_km} → segments = {n_segments}")
    print(f"🧾 Rows: base = {len(base_rows)} → phased = {len(segmented_rows)}")
    print(f"✅ Wrote: {out_path}")



if __name__ == "__main__":
    main()
