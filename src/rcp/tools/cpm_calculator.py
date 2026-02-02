from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Tuple
import math
import re

try:
    # CrewAI v0.70+ style
    from crewai.tools import tool
except Exception:
    # Fallback: older style
    from crewai import tool

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
OUTPUT_CLI = PROJECT_ROOT / "output"
OUTPUT_GRADIO = PROJECT_ROOT / "src" / "rcp" / "output"
USE_GRADIO = os.getenv("RCP_MODE") == "gradio"
OUTPUT_DIR = OUTPUT_GRADIO if USE_GRADIO else OUTPUT_CLI




# -----------------------------
# Helpers: Markdown table IO
# -----------------------------

def _read_text(path: Path) -> str:
    if not path.exists():
        raise FileNotFoundError(f"Input file not found: {path}")
    return path.read_text(encoding="utf-8")


def _parse_md_table(md: str) -> Tuple[List[str], List[Dict[str, str]]]:
    """
    Parse a GitHub-flavored markdown table into headers + list of row dicts.
    Expects a header row, separator row, then data rows.

    Returns:
      headers: list[str]
      rows: list[dict[str,str]] where missing cells become "".
    """
    lines = [ln.strip() for ln in md.splitlines() if ln.strip()]
    # Find the first line that looks like a table header (starts and ends with |)
    start_idx = None
    for i, ln in enumerate(lines):
        if ln.startswith("|") and ln.endswith("|") and ln.count("|") >= 3:
            # next non-empty line is usually separator
            if i + 1 < len(lines) and set(lines[i + 1].replace("|", "").replace("-", "").replace(":", "").strip()) == set():
                start_idx = i
                break
    if start_idx is None:
        raise ValueError("Could not find a markdown table (header + separator) in the input.")

    header_line = lines[start_idx]
    sep_line = lines[start_idx + 1]
    data_lines = lines[start_idx + 2 :]

    headers = [h.strip() for h in header_line.strip("|").split("|")]
    if not headers or any(h == "" for h in headers):
        raise ValueError("Invalid table headers detected.")

    # Validate separator loosely
    if "|" not in sep_line or "-" not in sep_line:
        raise ValueError("Invalid markdown separator row under headers.")

    rows: List[Dict[str, str]] = []
    for ln in data_lines:
        if not (ln.startswith("|") and ln.endswith("|")):
            # stop at first non-table line
            break
        cells = [c.strip() for c in ln.strip("|").split("|")]
        # pad or trim to headers length
        if len(cells) < len(headers):
            cells += [""] * (len(headers) - len(cells))
        elif len(cells) > len(headers):
            cells = cells[: len(headers)]
        row = {headers[j]: cells[j] for j in range(len(headers))}
        rows.append(row)

    if not rows:
        raise ValueError("Table parsed, but no data rows were found.")
    return headers, rows


def _render_md_table(headers: List[str], rows: List[Dict[str, str]]) -> str:
    def esc(x: str) -> str:
        return (x or "").replace("\n", " ").strip()

    out: List[str] = []
    out.append("| " + " | ".join(headers) + " |")
    out.append("|" + "|".join(["---"] * len(headers)) + "|")
    for r in rows:
        out.append("| " + " | ".join(esc(r.get(h, "")) for h in headers) + " |")
    return "\n".join(out) + "\n"


# -----------------------------
# CPM core
# -----------------------------

@dataclass
class Activity:
    phase_number: str
    milestone_name: str
    activity_id: str
    activity_name: str
    duration: int
    predecessors: List[str]

    # CPM results
    ES: int = 0
    EF: int = 0
    LS: int = 0
    LF: int = 0
    TF: int = 0
    FF: int = 0


def _parse_int_duration(raw: str) -> int:
    raw = (raw or "").strip()
    if raw == "":
        return 0
    # allow "3", "3.0", etc.
    try:
        v = float(raw)
        if math.isnan(v) or math.isinf(v):
            return 0
        # CPM in days -> int
        return int(round(v))
    except Exception:
        # last resort: pull first number
        m = re.search(r"[-+]?\d*\.?\d+", raw)
        if not m:
            return 0
        return int(round(float(m.group(0))))


def _parse_preds(raw: str) -> List[str]:
    raw = (raw or "").strip()
    if raw == "":
        return []
    # split by comma
    parts = [p.strip() for p in raw.split(",")]
    return [p for p in parts if p]


def _topological_sort(nodes: List[str], preds_map: Dict[str, List[str]]) -> List[str]:
    """
    Kahn's algorithm. Raises if cycle detected.
    """
    indeg: Dict[str, int] = {n: 0 for n in nodes}
    succ: Dict[str, List[str]] = {n: [] for n in nodes}

    for n in nodes:
        for p in preds_map.get(n, []):
            if p not in indeg:
                # allow external predecessor references? treat as missing node error
                raise ValueError(f"Predecessor '{p}' referenced by '{n}' is not in the activities table.")
            indeg[n] += 1
            succ[p].append(n)

    q = [n for n in nodes if indeg[n] == 0]
    order: List[str] = []
    while q:
        n = q.pop(0)
        order.append(n)
        for s in succ[n]:
            indeg[s] -= 1
            if indeg[s] == 0:
                q.append(s)

    if len(order) != len(nodes):
        remaining = [n for n in nodes if n not in order]
        raise ValueError(f"Cycle detected or disconnected dependency issue. Remaining nodes: {remaining[:20]}")
    return order


def _compute_cpm(acts: Dict[str, Activity]) -> None:
    ids = list(acts.keys())

    preds_map = {aid: acts[aid].predecessors[:] for aid in ids}
    succ_map: Dict[str, List[str]] = {aid: [] for aid in ids}
    for a, preds in preds_map.items():
        for p in preds:
            succ_map[p].append(a)

    topo = _topological_sort(ids, preds_map)

    # ---- Forward pass ----
    for aid in topo:
        a = acts[aid]
        if not a.predecessors:
            a.ES = 0
        else:
            a.ES = max(acts[p].EF for p in a.predecessors)
        a.EF = a.ES + a.duration

    project_duration = max(acts[aid].EF for aid in ids)

    # ---- Backward pass ----
    # Initialize LF for terminals
    for aid in ids:
        if not succ_map[aid]:
            acts[aid].LF = project_duration
            acts[aid].LS = acts[aid].LF - acts[aid].duration

    for aid in reversed(topo):
        a = acts[aid]
        if succ_map[aid]:
            a.LF = min(acts[s].LS for s in succ_map[aid])
            a.LS = a.LF - a.duration
        else:
            # already set as terminal, but safe
            a.LF = project_duration
            a.LS = a.LF - a.duration

    # ---- Floats ----
    for aid in ids:
        a = acts[aid]
        a.TF = a.LS - a.ES
        if succ_map[aid]:
            min_succ_ES = min(acts[s].ES for s in succ_map[aid])
            a.FF = min_succ_ES - a.EF
        else:
            a.FF = a.TF


# -----------------------------
# CrewAI Tool
# -----------------------------

@tool("compute_cpm_table")

def compute_cpm_table(
    input_md_path: str = "output/project_dependencies_durations_combined.md",
    output_md_path: str = "output/project_CPM_table.md",
) -> str:
    """
    Reads the combined dependencies+durations table (markdown), computes CPM:
      - Forward pass: ES/EF
      - Backward pass: LS/LF
      - Total float (TF) and Free float (FF)

    Writes a markdown table to output_md_path and returns a short status string.
    """
    # --- PATH RESOLUTION FIX (same trick as dependency_generator) ---
    input_arg = Path(input_md_path)

    if not input_arg.is_absolute() and input_arg.parent == Path("."):
        input_arg = OUTPUT_DIR / input_arg.name
    in_path = input_arg if input_arg.is_absolute() else (PROJECT_ROOT / input_arg)

    if not in_path.exists():
        raise FileNotFoundError(f"Input file not found: {in_path}")

    output_arg = Path(output_md_path)
    out_path = output_arg if output_arg.is_absolute() else (OUTPUT_DIR / output_arg.name)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    # --- NOW continue with the ORIGINAL LOGIC ---

    md = _read_text(in_path)
    headers, rows = _parse_md_table(md)

    required = [
        "Phase number",
        "Milestone name",
        "Activity ID",
        "Activity name",
        "Duration (days)",
        "Predecessors (Activity IDs)",
    ]
    missing = [c for c in required if c not in headers]
    if missing:
        raise ValueError(f"Input table is missing required columns: {missing}")

    acts: Dict[str, Activity] = {}
    for r in rows:
        aid = (r.get("Activity ID") or "").strip()
        if not aid:
            raise ValueError("Found a row with empty Activity ID.")
        if aid in acts:
            raise ValueError(f"Duplicate Activity ID found: {aid}")

        act = Activity(
            phase_number=(r.get("Phase number") or "").strip(),
            milestone_name=(r.get("Milestone name") or "").strip(),
            activity_id=aid,
            activity_name=(r.get("Activity name") or "").strip(),
            duration=_parse_int_duration(r.get("Duration (days)", "")),
            predecessors=_parse_preds(r.get("Predecessors (Activity IDs)", "")),
        )
        acts[aid] = act

    _compute_cpm(acts)

    # Output table: keep original columns + CPM columns
    out_headers = required + ["ES", "EF", "LS", "LF", "Total Float (TF)", "Free Float (FF)", "Critical?"]
    out_rows: List[Dict[str, str]] = []
    for r in rows:
        aid = (r.get("Activity ID") or "").strip()
        a = acts[aid]
        critical = "YES" if a.TF == 0 else ""
        out_rows.append({
            "Phase number": a.phase_number,
            "Milestone name": a.milestone_name,
            "Activity ID": a.activity_id,
            "Activity name": a.activity_name,
            "Duration (days)": str(a.duration),
            "Predecessors (Activity IDs)": ", ".join(a.predecessors),
            "ES": str(a.ES),
            "EF": str(a.EF),
            "LS": str(a.LS),
            "LF": str(a.LF),
            "Total Float (TF)": str(a.TF),
            "Free Float (FF)": str(a.FF),
            "Critical?": critical,
        })

    out_md = _render_md_table(out_headers, out_rows)
    out_path.write_text(out_md, encoding="utf-8")

    return f"CPM computed successfully. Wrote: {out_path.as_posix()}"


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Compute CPM table from dependencies + durations")
    parser.add_argument(
        "--input",
        default="output/project_dependencies_durations_combined.md",
        help="Input markdown table path",
    )
    parser.add_argument(
        "--output",
        default="output/project_CPM_table.md",
        help="Output CPM markdown table path",
    )

    args = parser.parse_args()

    result = compute_cpm_table(
        input_md_path=args.input,
        output_md_path=args.output,
    )

    print(result)

