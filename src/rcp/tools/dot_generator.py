# # from pathlib import Path
# # from crewai.tools import tool


# # @tool("generate_dot_from_cpm")
# # def generate_dot_from_cpm(
# #     cpm_md_path: str = "output/project_CPM_table.md",
# #     dot_out_path: str = "output/project_network_diagram.dot",
# # ) -> str:
# #     """
# #     Generate a Graphviz DOT CPM network from a CPM markdown table.
# #     Assumes valid, clean input (POC version).
# #     """

# #     lines = [l.strip() for l in Path(cpm_md_path).read_text().splitlines() if l.startswith("|")][2:]

# #     rows = [ [c.strip() for c in l.strip("|").split("|")] for l in lines ]

# #     dot = [
# #         "digraph CPM {",
# #         "  rankdir=LR;",
# #         "  node [shape=plaintext fontname=Arial];",
# #         "  edge [fontname=Arial];",
# #         ""
# #     ]

# #     activities = []

# #     for r in rows:
# #         aid, name, dur, es, ef, ls, lf, _, _, crit = r
# #         critical = crit.lower().startswith("y")
# #         bg = "red" if critical else "white"
# #         fg = "white" if critical else "black"

# #         dot.append(
# #             f'''  "{aid}" [label=<
# # <TABLE BORDER="0" CELLBORDER="1" CELLSPACING="0" CELLPADDING="6" BGCOLOR="{bg}">
# #   <TR>
# #     <TD><FONT COLOR="{fg}">ES: {es}</FONT></TD>
# #     <TD>
# #       <B><FONT COLOR="{fg}" POINT-SIZE="16">{aid}</FONT></B><BR/>
# #       <FONT COLOR="{fg}" POINT-SIZE="11">{name}</FONT>
# #     </TD>
# #     <TD><FONT COLOR="{fg}">EF: {ef}</FONT></TD>
# #   </TR>
# #   <TR>
# #     <TD><FONT COLOR="{fg}">LS: {ls}</FONT></TD>
# #     <TD><FONT COLOR="{fg}">Dur: {dur}d</FONT></TD>
# #     <TD><FONT COLOR="{fg}">LF: {lf}</FONT></TD>
# #   </TR>
# # </TABLE>
# # >];'''
# #         )

# #         activities.append((aid, critical))

# #     dot.append("")

# #     for (a1, c1), (a2, c2) in zip(activities, activities[1:]):
# #         style = 'color=red penwidth=2.5' if c1 and c2 else 'color=gray40 penwidth=1.2'
# #         dot.append(f'  "{a1}" -> "{a2}" [{style}];')

# #     dot.append("}")

# #     Path(dot_out_path).write_text("\n".join(dot))
# #     return f"DOT written to {dot_out_path}"

# # ------------------------------------------------------------------------------------------


# # To run the crip file, you have to be in the main RCP folder

# from pathlib import Path
# from crewai.tools import tool


# @tool("generate_dot_from_cpm")
# def generate_dot_from_cpm(
#     cpm_md_path: str = "output/project_CPM_table.md",
#     dot_out_path: str = "output/project_network_diagram.dot",
# ) -> str:
#     """
#     Generate a Graphviz DOT CPM network from a CPM markdown table.
#     Uses the 'Predecessors (Activity IDs)' column to create edges (FS).
#     """

#     lines = [
#         l.strip()
#         for l in Path(cpm_md_path).read_text(encoding="utf-8").splitlines()
#         if l.strip().startswith("|")
#     ][2:]  # skip header + separator

#     rows = [[c.strip() for c in l.strip("|").split("|")] for l in lines]
#     if not rows:
#         raise ValueError(f"No CPM rows found in {cpm_md_path}")

#     dot = [
#         "digraph CPM {",
#         "  rankdir=LR;",
#         "  node [shape=plaintext fontname=Arial];",
#         "  edge [fontname=Arial];",
#         ""
#     ]

#     # Store activity meta for styling edges
#     activity_crit = {}
#     activity_preds = {}

#     for r in rows:
#         # Expected 11 columns:
#         # 0 ID | 1 name | 2 dur | 3 ES | 4 EF | 5 LS | 6 LF | 7 TF | 8 FF | 9 critical | 10 predecessors
#         if len(r) < 11:
#             raise ValueError(f"Expected >= 11 columns per row, got {len(r)}. Row: {r}")

#         aid, name, dur, es, ef, ls, lf, _, _, crit, preds_cell = r[:11]

#         critical = str(crit).strip().lower().startswith("y")
#         bg = "red" if critical else "white"
#         fg = "white" if critical else "black"

#         dot.append(
#             f'''  "{aid}" [label=<
# <TABLE BORDER="0" CELLBORDER="1" CELLSPACING="0" CELLPADDING="6" BGCOLOR="{bg}">
#   <TR>
#     <TD><FONT COLOR="{fg}">ES: {es}</FONT></TD>
#     <TD>
#       <B><FONT COLOR="{fg}" POINT-SIZE="16">{aid}</FONT></B><BR/>
#       <FONT COLOR="{fg}" POINT-SIZE="11">{name}</FONT>
#     </TD>
#     <TD><FONT COLOR="{fg}">EF: {ef}</FONT></TD>
#   </TR>
#   <TR>
#     <TD><FONT COLOR="{fg}">LS: {ls}</FONT></TD>
#     <TD><FONT COLOR="{fg}">Dur: {dur}d</FONT></TD>
#     <TD><FONT COLOR="{fg}">LF: {lf}</FONT></TD>
#   </TR>
# </TABLE>
# >];'''
#         )

#         activity_crit[aid] = critical

#         preds_cell = (preds_cell or "").strip()
#         if preds_cell in {"—", "-", ""}:
#             preds = []
#         else:
#             preds = [p.strip() for p in preds_cell.split(",") if p.strip()]

#         activity_preds[aid] = preds

#     dot.append("")

#     # Edges: predecessor -> activity
#     for aid, preds in activity_preds.items():
#         for p in preds:
#             if p not in activity_crit:
#                 continue  # skip unknown IDs to avoid graphviz warnings
#             style = "color=red penwidth=2.5" if (activity_crit[p] and activity_crit[aid]) else "color=gray40 penwidth=1.2"
#             dot.append(f'  "{p}" -> "{aid}" [{style}];')

#     dot.append("}")

#     Path(dot_out_path).write_text("\n".join(dot), encoding="utf-8")
#     return f"DOT written to {dot_out_path}"

# if __name__ == "__main__":
#     print("Running DOT generator standalone...")
#     result = generate_dot_from_cpm.run(
#         cpm_md_path="output/project_CPM_table.md",
#         dot_out_path="output/project_network_diagram.dot",
#     )
#     print(result)


from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Tuple
import html

from crewai.tools import tool


# -----------------------------
# Markdown table parser (robust)
# -----------------------------

def _parse_md_table(path: str) -> Tuple[List[str], List[Dict[str, str]]]:
    text = Path(path).read_text(encoding="utf-8")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    # find header + separator
    start = None
    for i in range(len(lines) - 1):
        if lines[i].startswith("|") and lines[i].endswith("|") and lines[i + 1].startswith("|"):
            if "-" in lines[i + 1]:
                start = i
                break
    if start is None:
        raise ValueError(f"Could not find a markdown table in: {path}")

    headers = [h.strip() for h in lines[start].strip("|").split("|")]
    data_lines = []
    for ln in lines[start + 2 :]:
        if ln.startswith("|") and ln.endswith("|"):
            data_lines.append(ln)
        else:
            break

    rows: List[Dict[str, str]] = []
    for ln in data_lines:
        cells = [c.strip() for c in ln.strip("|").split("|")]
        if len(cells) < len(headers):
            cells += [""] * (len(headers) - len(cells))
        if len(cells) > len(headers):
            cells = cells[: len(headers)]
        rows.append({headers[j]: cells[j] for j in range(len(headers))})

    return headers, rows


def _split_preds(cell: str) -> List[str]:
    cell = (cell or "").strip()
    if cell in {"", "-", "—"}:
        return []
    return [p.strip() for p in cell.split(",") if p.strip()]


def _seg_from_phase(phase_number: str, activity_id: str) -> str:
    """
    Try to infer segment label (S01, S02...) from Phase number or Activity ID.
    """
    phase_number = (phase_number or "").strip()
    if phase_number.startswith("S") and "-P" in phase_number:
        return phase_number.split("-P", 1)[0]  # S01
    activity_id = (activity_id or "").strip()
    if activity_id.startswith("S") and "-P" in activity_id:
        return activity_id.split("-P", 1)[0]
    # fallback for SUPER nodes
    return "CORE"


@tool("generate_dot_from_cpm")
def generate_dot_from_cpm(
    cpm_md_path: str = "output/project_CPM_table.md",
    dot_out_path: str = "output/project_network_diagram.dot",
    cluster_by_segment: bool = True,
) -> str:
    """
    Generate a Graphviz DOT CPM network from the CPM markdown table.

    - Nodes are rendered as HTML-like tables (ES/EF/LS/LF + ID + name).
    - Edges are created from 'Predecessors (Activity IDs)' (FS).
    - Node is red if 'Critical?' == YES.
    - Edge is red only if it is a driving critical link:
        pred is critical AND succ is critical AND succ.ES == pred.EF
      otherwise gray.

    Output: DOT written to dot_out_path.
    """

    required_cols = [
        "Phase number",
        "Milestone name",
        "Activity ID",
        "Activity name",
        "Duration (days)",
        "Predecessors (Activity IDs)",
        "ES",
        "EF",
        "LS",
        "LF",
        "Critical?",
    ]

    headers, rows = _parse_md_table(cpm_md_path)
    missing = [c for c in required_cols if c not in headers]
    if missing:
        raise ValueError(
            f"CPM table is missing required columns {missing}. "
            f"Found headers: {headers}"
        )

    # Build activity dict
    acts: Dict[str, Dict[str, str]] = {}
    for r in rows:
        aid = (r.get("Activity ID") or "").strip()
        if not aid:
            continue
        acts[aid] = r

    if not acts:
        raise ValueError(f"No activities found in {cpm_md_path}")

    # Precompute numeric ES/EF for driving-edge check
    def _to_int(x: str) -> int:
        try:
            return int(float((x or "0").strip()))
        except Exception:
            return 0

    es_map = {aid: _to_int(acts[aid].get("ES", "0")) for aid in acts}
    ef_map = {aid: _to_int(acts[aid].get("EF", "0")) for aid in acts}
    crit_map = {aid: str(acts[aid].get("Critical?", "")).strip().upper() == "YES" for aid in acts}
    preds_map = {aid: _split_preds(acts[aid].get("Predecessors (Activity IDs)", "")) for aid in acts}

    # Group by segment (optional)
    seg_to_ids: Dict[str, List[str]] = {}
    for aid, r in acts.items():
        seg = _seg_from_phase(r.get("Phase number", ""), aid)
        seg_to_ids.setdefault(seg, []).append(aid)

    # DOT header
    dot: List[str] = [
        "digraph CPM {",
        "  rankdir=LR;",
        "  splines=true;",
        "  nodesep=0.35;",
        "  ranksep=0.55;",
        "  node [shape=plaintext fontname=Arial];",
        "  edge [fontname=Arial];",
        "",
    ]

    def _node_label(aid: str) -> str:
        r = acts[aid]
        name = html.escape((r.get("Activity name") or "").strip())
        # keep SUPER nodes clean
        if aid in {"SUPER_START", "SUPER_FINISH"}:
            name = aid

        dur = html.escape((r.get("Duration (days)") or "").strip())
        es = html.escape((r.get("ES") or "").strip())
        ef = html.escape((r.get("EF") or "").strip())
        ls = html.escape((r.get("LS") or "").strip())
        lf = html.escape((r.get("LF") or "").strip())

        critical = crit_map.get(aid, False)
        bg = "firebrick3" if critical else "white"
        fg = "white" if critical else "black"

        # slightly larger ID, smaller name
        return f'''  "{aid}" [label=<
<TABLE BORDER="0" CELLBORDER="1" CELLSPACING="0" CELLPADDING="6" BGCOLOR="{bg}">
  <TR>
    <TD><FONT COLOR="{fg}">ES: {es}</FONT></TD>
    <TD>
      <B><FONT COLOR="{fg}" POINT-SIZE="16">{html.escape(aid)}</FONT></B><BR/>
      <FONT COLOR="{fg}" POINT-SIZE="10">{name}</FONT>
    </TD>
    <TD><FONT COLOR="{fg}">EF: {ef}</FONT></TD>
  </TR>
  <TR>
    <TD><FONT COLOR="{fg}">LS: {ls}</FONT></TD>
    <TD><FONT COLOR="{fg}">Dur: {dur}d</FONT></TD>
    <TD><FONT COLOR="{fg}">LF: {lf}</FONT></TD>
  </TR>
</TABLE>
>];'''

    # Write nodes (optionally in clusters)
    if cluster_by_segment:
        # Keep CORE (SUPER nodes) outside clusters
        for core in ["SUPER_START", "SUPER_FINISH"]:
            if core in acts:
                dot.append(_node_label(core))
        dot.append("")

        # Deterministic ordering: CORE first excluded, then S01, S02, ...
        for seg in sorted([s for s in seg_to_ids.keys() if s != "CORE"]):
            dot.append(f'  subgraph "cluster_{seg}" {{')
            dot.append('    style="rounded";')
            dot.append('    color="gray70";')
            dot.append(f'    label="{seg}";')
            for aid in seg_to_ids[seg]:
                if aid in {"SUPER_START", "SUPER_FINISH"}:
                    continue
                dot.append("    " + _node_label(aid).lstrip())
            dot.append("  }")
            dot.append("")
    else:
        for aid in acts:
            dot.append(_node_label(aid))
        dot.append("")

    # Edges: predecessor -> activity
    for succ, preds in preds_map.items():
        for pred in preds:
            if pred not in acts:
                # skip unknown IDs silently (keeps graphviz happy)
                continue

            driving_critical = (
                crit_map.get(pred, False)
                and crit_map.get(succ, False)
                and es_map.get(succ, 0) == ef_map.get(pred, 0)
            )

            style = 'color="firebrick3" penwidth=2.8' if driving_critical else 'color="gray40" penwidth=1.2'
            dot.append(f'  "{pred}" -> "{succ}" [{style}];')

    dot.append("}")

    out_path = Path(dot_out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(dot), encoding="utf-8")

    return f"DOT written to {out_path.as_posix()}"


if __name__ == "__main__":
    print("Running DOT generator standalone...")
    result = generate_dot_from_cpm.run(
        cpm_md_path="output/project_CPM_table.md",
        dot_out_path="output/project_network_diagram.dot",
        cluster_by_segment=True,
    )
    print(result)
