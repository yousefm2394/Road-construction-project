"""
Road Intake Agent (Gradio)

Runs as a normal Python script:
    python intake_agent.py

Goal:
- Ask a government official a sequence of structured questions about a proposed road.
- Validate the final answers against a Pydantic model.
- (Next step) Save the validated JSON to a road_intake file for downstream agents.
"""

from __future__ import annotations

import datetime as dt
from enum import Enum
from typing import List, Optional, Tuple, Any, Dict

import gradio as gr
from pydantic import BaseModel, ValidationError, conint, confloat
import json
from pathlib import Path
import subprocess





# ----------------------------
# Enums (single/multi select)
# ----------------------------

class MainObjective(str, Enum):
    NEW_LINK = "New highway link"
    ACCESS = "Access road"
    REHAB = "Rehabilitation"
    WIDEN = "Widening/Upgrading"
    BYPASS = "Bypass/Realignment"
    OVERLAY = "Maintenance overlay"


class Terrain(str, Enum):
    FLAT = "Flat"
    ROLLING = "Rolling"
    MOUNTAIN = "Mountainous"
    COASTAL = "Coastal"
    DESERT = "Desert"
    URBAN = "Urban"


class TrafficCapacity(str, Enum):
    LIGHT = "Light vehicles"
    MIXED = "Mixed traffic"
    HEAVY = "Heavy trucks dominant"
    BUS = "Bus corridor"
    INDUSTRIAL = "Industrial/logistics"


class Classification(str, Enum):
    RURAL_A = "Rural Class A"
    RURAL_B = "Rural Class B"
    URBAN_ARTERIAL = "Urban arterial"
    COLLECTOR = "Collector"
    LOCAL = "Local street"
    EXPRESSWAY = "Expressway"


class QualityLevel(str, Enum):
    STANDARD_15 = "Standard (15-year)"
    HIGH_20 = "High (20-year)"
    VERY_HIGH_25_30 = "Very high (25–30-year/min-maintenance)"


class DesignStandard(str, Enum):
    AASHTO = "AASHTO"
    EGYPTIAN_CODE = "Egyptian Code"
    BS_EN = "BS/EN"
    OTHER = "Other"


class AncillaryFeature(str, Enum):
    SIDEWALKS = "Sidewalks"
    LIGHTING = "Street lighting"
    SIGNAGE = "Signage & Markings"
    BUS_BAYS = "Bus bays/Stops"
    MEDIAN = "Median/Footpaths"
    NONE = "None"


class Drainage(str, Enum):
    SIDE_DRAINS = "Side drains only"
    SIDE_DRAINS_CULVERTS = "Side drains + culverts"
    CLOSED = "Closed drainage (manholes/catchpits)"
    TBC = "To be confirmed"
    NONE = "None"


class WorkHours(str, Enum):
    NO_RESTRICTIONS = "No restrictions (daytime)"
    DAY = "Daytime only"
    NIGHT = "Night works only"
    MIXED = "Mixed day/night"
    RESTRICTED = "Restricted windows (text)"


class SafetyStd(str, Enum):
    COMPANY = "Company HSE + local regs"
    CLIENT = "Client HSE manual"
    ISO45001 = "ISO 45001"
    OTHER = "Other"


# ----------------------------
# Data model (validated output)
# ----------------------------

class RoadIntake(BaseModel):
    main_objective: MainObjective

    length_km: confloat(gt=0)
    typical_lane_count: conint(ge=1)
    shoulder_width_m: Optional[confloat(gt=0)] = None

    location_text: str
    terrain: Terrain

    traffic_capacity: TrafficCapacity

    classification: Classification
    design_speed_kph: conint(ge=20, le=140)

    quality_level: QualityLevel

    design_standards: List[DesignStandard]
    design_standards_other_text: Optional[str] = None

    ancillary_works: List[AncillaryFeature]

    drainage: Drainage

    start_date: dt.date
    target_duration_days: conint(gt=0)

    work_hours: WorkHours
    restricted_windows_text: Optional[str] = None

    safety_standards: SafetyStd
    safety_other_text: Optional[str] = None
    trir_target: Optional[confloat(gt=0)] = None
    lti_target: Optional[conint(ge=0)] = None
    toolbox_talks_per_week: Optional[conint(ge=0)] = None


# ----------------------------
# Parsing helpers
# ----------------------------

def enum_options(enum_cls: type[Enum]) -> List[str]:
    return [e.value for e in enum_cls]  # human-friendly display labels


def map_to_enum(enum_cls: type[Enum], value: Any):
    if value is None:
        return None
    for e in enum_cls:
        if value == e.value or str(value) == e.name:
            return e
    return None


def parse_date(value: Any) -> Optional[dt.date]:
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None

    # Common, predictable formats first
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d %b %Y", "%d %B %Y", "%Y/%m/%d"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass

    # Last resort: try fromisoformat variants
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        return None


# ----------------------------
# Questions: (key, meta, parser)
# meta.ui_kind in: single, multi, number, number_int, number_optional, text, text_optional, date
# ----------------------------

Question = Tuple[str, Dict[str, Any], Any]

QUESTIONS: List[Question] = [
    ("main_objective",
     {"prompt": "Main objective?", "ui_kind": "single", "options": enum_options(MainObjective)},
     lambda v, st: map_to_enum(MainObjective, v)),

    ("length_km",
     {"prompt": "Total length (km)?", "ui_kind": "number"},
     lambda v, st: float(v) if v not in (None, "") else None),

    ("typical_lane_count",
     {"prompt": "Typical lane count?", "ui_kind": "number_int"},
     lambda v, st: int(v) if v not in (None, "") else None),

    ("shoulder_width_m",
     {"prompt": "Shoulder width (m)? (optional)", "ui_kind": "number_optional"},
     lambda v, st: None if v in (None, "") else float(v)),

    ("location_text",
     {"prompt": "Location (short text)", "ui_kind": "text"},
     lambda v, st: (str(v).strip() if v else None)),

    ("terrain",
     {"prompt": "Terrain?", "ui_kind": "single", "options": enum_options(Terrain)},
     lambda v, st: map_to_enum(Terrain, v)),

    ("traffic_capacity",
     {"prompt": "Traffic capacity?", "ui_kind": "single", "options": enum_options(TrafficCapacity)},
     lambda v, st: map_to_enum(TrafficCapacity, v)),

    ("classification",
     {"prompt": "Classification?", "ui_kind": "single", "options": enum_options(Classification)},
     lambda v, st: map_to_enum(Classification, v)),

    ("design_speed_kph",
     {"prompt": "Design speed (kph)", "ui_kind": "number_int"},
     lambda v, st: int(v) if v not in (None, "") else None),

    ("quality_level",
     {"prompt": "Quality level?", "ui_kind": "single", "options": enum_options(QualityLevel)},
     lambda v, st: map_to_enum(QualityLevel, v)),

    ("design_standards",
     {"prompt": "Design standards (multi-select)", "ui_kind": "multi", "options": enum_options(DesignStandard)},
     lambda v, st: [map_to_enum(DesignStandard, item) for item in (v or [])]),

    ("design_standards_other_text",
     {"prompt": "If 'Other' was selected, specify (optional)", "ui_kind": "text_optional"},
     lambda v, st: (str(v).strip() if v else None)),

    ("ancillary_works",
     {"prompt": "Ancillary works (multi-select)", "ui_kind": "multi", "options": enum_options(AncillaryFeature)},
     lambda v, st: [map_to_enum(AncillaryFeature, item) for item in (v or [])]),

    ("drainage",
     {"prompt": "Stormwater / drainage approach?", "ui_kind": "single", "options": enum_options(Drainage)},
     lambda v, st: map_to_enum(Drainage, v)),

    ("start_date",
     {"prompt": "Expected start date (YYYY-MM-DD or '1 Jan 2025')", "ui_kind": "date"},
     lambda v, st: parse_date(v)),

    ("target_duration_days",
     {"prompt": "Target duration (days)", "ui_kind": "number_int"},
     lambda v, st: int(v) if v not in (None, "") else None),

    ("work_hours",
     {"prompt": "Work-hour restrictions?", "ui_kind": "single", "options": enum_options(WorkHours)},
     lambda v, st: map_to_enum(WorkHours, v)),

    ("restricted_windows_text",
     {"prompt": "If 'Restricted windows', specify (optional)", "ui_kind": "text_optional"},
     lambda v, st: (str(v).strip() if v else None)),

    ("safety_standards",
     {"prompt": "Safety standards?", "ui_kind": "single", "options": enum_options(SafetyStd)},
     lambda v, st: map_to_enum(SafetyStd, v)),

    ("safety_other_text",
     {"prompt": "If 'Other', specify (optional)", "ui_kind": "text_optional"},
     lambda v, st: (str(v).strip() if v else None)),

    ("trir_target",
     {"prompt": "TRIR target (optional)", "ui_kind": "number_optional"},
     lambda v, st: None if v in (None, "",0,0.0) else float(v)),

    ("lti_target",
     {"prompt": "LTI target (optional)", "ui_kind": "number_optional"},
     lambda v, st: None if v in (None, "") else int(v)),

    ("toolbox_talks_per_week",
     {"prompt": "Toolbox talks/week (optional)", "ui_kind": "number_optional"},
     lambda v, st: None if v in (None, "") else int(v)),
]


# ----------------------------
# Intake state machine
# ----------------------------

class IntakeState:
    def __init__(self, questions: List[Question], model_cls: type[BaseModel]):
        self.Q = questions
        self.Model = model_cls
        self.i = 0
        self.state: Dict[str, Any] = {}

    def reset(self):
        self.i = 0
        self.state = {}

    def current_meta(self) -> Dict[str, Any]:
        return self.Q[self.i][1] if self.i < len(self.Q) else {}

    def prompt(self) -> str:
        if self.i < len(self.Q):
            return self.current_meta().get("prompt", "…")
        return "All questions answered. Click **Validate**."

    def handle(self, value: Any) -> str:
        if self.i >= len(self.Q):
            return "All questions answered. Click **Validate**."

        key, meta, parser = self.Q[self.i]
        ui_kind = (meta.get("ui_kind") or "").lower()
        parsed = parser(value, self.state)

        is_optional = "optional" in ui_kind
        if parsed is None and not is_optional:
            return f"Please provide a valid value.\n\n{self.prompt()}"

        self.state[key] = parsed
        self.i += 1
        return self.prompt()

    def check(self):
        try:
            m = self.Model(**self.state)
            return True, m
        except ValidationError as e:
            return False, e


# ----------------------------
# Gradio app
# ----------------------------

agent = IntakeState(QUESTIONS, RoadIntake)


def _active_value(
    ui_kind: str,
    radio_v, chk_v, num_v, numi_v, numopt_v,
    date_txt_v, text_v, textopt_v
):
    if ui_kind == "single":
        return radio_v
    if ui_kind == "multi":
        return chk_v
    if ui_kind == "number":
        return num_v
    if ui_kind == "number_int":
        return numi_v
    if ui_kind == "number_optional":
        return None if (numopt_v is None or str(numopt_v).strip() == "") else numopt_v
    if ui_kind == "date":
        return date_txt_v
    if ui_kind == "text":
        return text_v
    if ui_kind == "text_optional":
        return textopt_v
    return None


def render_current():
    meta = agent.current_meta()
    if agent.i >= len(agent.Q):
        return (
            gr.update(value="All questions answered. Click **Validate**.", visible=True),
            gr.update(visible=False), gr.update(visible=False),
            gr.update(visible=False), gr.update(visible=False), gr.update(visible=False),
            gr.update(visible=False), gr.update(visible=False), gr.update(visible=False),
        )

    prompt = meta.get("prompt", "")
    ui_kind = meta.get("ui_kind", "text")
    options = meta.get("options", [])

    q_label_u = gr.update(value=f"### {prompt}", visible=True)

    radio_u = gr.update(choices=options, visible=(ui_kind == "single"), value=None)
    chk_u = gr.update(choices=options, visible=(ui_kind == "multi"), value=[])
    num_u = gr.update(visible=(ui_kind == "number"), value=None)
    numi_u = gr.update(visible=(ui_kind == "number_int"), value=None)
    numopt_u = gr.update(visible=(ui_kind == "number_optional"), value=None)
    date_u = gr.update(visible=(ui_kind == "date"), value="")
    text_u = gr.update(visible=(ui_kind == "text"), value="")
    textopt_u = gr.update(visible=(ui_kind == "text_optional"), value="")

    return q_label_u, radio_u, chk_u, num_u, numi_u, numopt_u, date_u, text_u, textopt_u


def on_reset():
    agent.reset()
    q_label_u, radio_u, chk_u, num_u, numi_u, numopt_u, date_u, text_u, textopt_u = render_current()
    out_u = gr.update(value="Reset. Let's start again.", visible=True)
    return q_label_u, radio_u, chk_u, num_u, numi_u, numopt_u, date_u, text_u, textopt_u, out_u


def on_next(ui_kind, radio, checkbox, number, number_int, number_optional, date_txt, text, text_optional):
    value = _active_value(ui_kind, radio, checkbox, number, number_int, number_optional, date_txt, text, text_optional)
    msg = agent.handle(value)

    q_label_u, radio_u, chk_u, num_u, numi_u, numopt_u, date_u, text_u, textopt_u = render_current()
    out_u = gr.update(value=msg, visible=True)

    # keep ui_kind in sync with the next question
    next_kind = agent.current_meta().get("ui_kind", "text") if agent.i < len(agent.Q) else "done"
    return (
        next_kind,  # <-- State must get a raw value, not gr.update(...)
        q_label_u, radio_u, chk_u, num_u, numi_u, numopt_u, date_u, text_u, textopt_u, out_u
    )


def on_validate():
    ok, payload = agent.check()

    if not ok:
        return gr.update(value="❌ Validation failed.\n\n" + str(payload), visible=True)

    model: RoadIntake = payload

    # --- Save to your project inputs folder (exactly like your screenshot structure) ---
    # If this file is at: <project_root>/src/rcp/intake_app.py
    project_root = Path(__file__).resolve().parents[2]
    out_path = project_root / "src" / "rcp" / "inputs" / "road_requirements.json"
    if out_path.exists():
        out_path.unlink()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(model.model_dump_json(indent=2, exclude_none=True), encoding="utf-8")

    # --- Kick off the CrewAI flow from the project root ---
    try:
        subprocess.run(["crewai", "flow", "kickoff"], cwd=project_root, check=True)
        return gr.update(
            value="✅ Valid intake saved, and flow kicked off.\n\nSaved to:\n`"
                  + str(out_path)
                  + "`\n\n```json\n"
                  + model.model_dump_json(indent=2, exclude_none=True)
                  + "\n```",
            visible=True
        )
    except Exception as e:
        return gr.update(
            value="✅ Valid intake saved, but flow kickoff failed.\n\nSaved to:\n`"
                  + str(out_path)
                  + "`\n\nError:\n"
                  + str(e),
            visible=True
        )



def build_demo() -> gr.Blocks:
    with gr.Blocks(title="Road Intake Agent") as demo:
        gr.Markdown("## Road Intake Agent\nAnswer the questions step-by-step. When done, click **Validate**.")

        q_label = gr.Markdown()

        ui_kind = gr.State(value=agent.current_meta().get("ui_kind", "text"))

        radio = gr.Radio(choices=[], visible=False, label=None)
        checkbox = gr.CheckboxGroup(choices=[], visible=False, label=None)

        number = gr.Number(visible=False, label=None)
        number_int = gr.Number(visible=False, label=None, precision=0)
        number_optional = gr.Number(visible=False, label=None)

        date_txt = gr.Textbox(visible=False, label=None, placeholder="YYYY-MM-DD (e.g., 2025-01-01)")
        text = gr.Textbox(visible=False, label=None)
        text_optional = gr.Textbox(visible=False, label=None)

        with gr.Row():
            next_btn = gr.Button("Next", variant="primary")
            validate_btn = gr.Button("Validate")
            reset_btn = gr.Button("Reset")

        out = gr.Markdown()

        # initial render
        q_label_u, radio_u, chk_u, num_u, numi_u, numopt_u, date_u, text_u, textopt_u = render_current()
        q_label.value = q_label_u["value"]

        # Hook events
        reset_btn.click(
            on_reset,
            outputs=[q_label, radio, checkbox, number, number_int, number_optional, date_txt, text, text_optional, out],
        )

        next_btn.click(
            on_next,
            inputs=[ui_kind, radio, checkbox, number, number_int, number_optional, date_txt, text, text_optional],
            outputs=[ui_kind, q_label, radio, checkbox, number, number_int, number_optional, date_txt, text, text_optional, out],
        )

        validate_btn.click(on_validate, outputs=[out])

        # set initial visibility/choices
        demo.load(
            fn=lambda: (agent.current_meta().get("ui_kind", "text"),) + render_current(),
            outputs=[ui_kind, q_label, radio, checkbox, number, number_int, number_optional, date_txt, text, text_optional],
        )

    return demo


if __name__ == "__main__":
    build_demo().launch()
