#!/usr/bin/env python
import json
import os
from pathlib import Path
from typing import List
from pydantic import BaseModel, Field, ConfigDict, field_validator, model_validator
from typing import List, Any

from crewai.flow.flow import Flow, listen, start
from crewai import Crew, Process
from rcp.crews.poem_crew.poem_crew import RCP_crew
import re


# -----------------------------
# Structured output (optional but recommended)
# -----------------------------
def clear_output_dir(output_dir: str = "output"):
    path = Path(output_dir)

    if not path.exists():
        return

    for item in path.iterdir():
        if item.is_file():
            item.unlink()
        elif item.is_dir():
            # If you ever create subfolders in output/, nuke them too
            import shutil
            shutil.rmtree(item)

class Milestone(BaseModel):
    number: str
    name: str
    description: str

class MilestonesResult(BaseModel):
    milestones: List[Milestone]


def extract_table_text(text: str) -> str:
    lines = [ln.rstrip() for ln in text.splitlines()]
    table_lines = [ln for ln in lines if ln.strip().startswith("|") and ln.strip().endswith("|")]
    if len(table_lines) < 2:
        raise ValueError("No markdown table lines found")
    return "\n".join(table_lines) + "\n"


def parse_markdown_table(text: str):
    """
    Extracts rows from a markdown table. Assumes a header row + separator row exist.
    Returns list of rows, where each row is a list of cell strings.
    """
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    table_lines = [ln for ln in lines if ln.startswith("|") and ln.endswith("|")]

    if len(table_lines) < 3:
        raise ValueError("No markdown table found (need header + separator + at least one row).")

    # Remove header + separator
    data_lines = table_lines[2:]

    rows = []
    for ln in data_lines:
        cells = [c.strip() for c in ln.strip("|").split("|")]
        rows.append(cells)

    return rows

def extract_first_json_and_rest(text: str):
    """
    Extract the first JSON object from text, and return (obj, rest_text).
    Uses JSONDecoder.raw_decode which is robust for "JSON followed by other text".
    """
    decoder = json.JSONDecoder()

    # find first '{' (start of JSON object)
    start_idx = text.find("{")
    if start_idx == -1:
        raise ValueError("No JSON object start '{' found in output.")

    obj, end_offset = decoder.raw_decode(text[start_idx:])
    end_idx = start_idx + end_offset
    rest = text[end_idx:].lstrip("\n")
    return obj, rest



# -----------------------------
# Flow state
# -----------------------------
class RoadFlowState(BaseModel):
    intake_path: str = ""
    intake: dict = {}
    road_json: str = ""
    milestones: MilestonesResult | None = None
    activities_json: dict | None = None
    activities_md: str = ""



class RoadScheduleFlow(Flow[RoadFlowState]):
    """
    Flow that:
    1) loads intake JSON
    2) asks the Senior Manager crew to research + propose milestones
    3) writes milestones to output/
    """

    @start()
    def load_intake(self):
        clear_output_dir("output")
        print("Cleared output directory")
        # Option A: hardcode a default path inside the repo
        default_path = Path(__file__).resolve().parent / "inputs" / "road_requirements.json"


        # Option B: allow env override
        intake_path = os.getenv("INTAKE_JSON_PATH", str(default_path))

        self.state.intake_path = intake_path
        self.state.intake = json.loads(Path(intake_path).read_text(encoding="utf-8"))
        self.state.road_json = json.dumps(self.state.intake, indent=2)

        print(f"Loaded intake JSON from: {self.state.intake_path}")
        return self.state

    @listen(load_intake)
    def senior_manager_milestones(self, state: RoadFlowState):
        print("Senior Manager: researching and proposing milestones...")


        inputs = {
            **state.intake,
            "road_json": state.road_json,
        }

        # result = RCP_crew().crew().kickoff(inputs=inputs)
        # crew_obj = RCP_crew()

        # milestones_crew = Crew(
        #     agents=[crew_obj.senior_manager()],
        #     tasks=[crew_obj.propose_milestones()],
        #     process=Process.sequential,
        #     verbose=True,
        # )

        # result = milestones_crew.kickoff(inputs=inputs)
        result = RCP_crew().crew().kickoff(inputs=inputs)
        print("RAW LLM OUTPUT:\n", result.raw)


        try:
            rows = parse_markdown_table(result.raw)
            os.makedirs("output", exist_ok=True)
            Path("output/project_milestone.md").write_text(extract_table_text(result.raw), encoding="utf-8")

            milestones = []
            for r in rows:
                # expecting 3 columns: Phase number | Brief description | Detailed description
                if len(r) < 3:
                    continue

                number, brief, detailed = r[0], r[1], r[2]
                milestones.append(Milestone(number=str(number), name=brief, description=detailed))

            if not milestones:
                raise ValueError("Parsed table but got zero valid rows.")

            self.state.milestones = MilestonesResult(milestones=milestones)

        except Exception as e:

            os.makedirs("output", exist_ok=True)
            Path("output/milestones_raw.txt").write_text(result.raw, encoding="utf-8")

            raise RuntimeError(f"Failed to parse milestones markdown table: {e}") from e
        return self.state




    @listen(senior_manager_milestones)
    def save_milestones(self):
        os.makedirs("output", exist_ok=True)

        out_path = Path("output") / "milestones.json"
        out_path.write_text(
            self.state.milestones.model_dump_json(indent=2),
            encoding="utf-8",
        )

        print(f"Saved milestones to: {out_path}")

    @listen(save_milestones)
    def general_manager_activities(self):
        print("General Manager: expanding milestones into activities...")

        os.makedirs("output", exist_ok=True)

        milestones_path = Path("output") / "milestones.json"
        milestones_json_str = milestones_path.read_text(encoding="utf-8")

        inputs = {
            **self.state.intake,
            "road_json": self.state.road_json,

            # Give GM the milestones in a very explicit, machine-friendly way
            "milestones_json": milestones_json_str,

            # # Also include the parsed list (sometimes helps the LLM)
            # "milestones": self.state.milestones.model_dump(),
        }

        crew_obj = RCP_crew()

        # activities_crew = Crew(
        #     agents=[crew_obj.general_manager()],
        #     tasks=[crew_obj.propose_activities()],
        #     process=Process.sequential,
        #     verbose=True,
        # )

        # result = activities_crew.kickoff(inputs=inputs)
        print("RAW LLM OUTPUT (activities):\n", result.raw)

        # Parse: JSON block first, then markdown table
        try:
            activities_obj, rest = extract_first_json_and_rest(result.raw)

            md_table = extract_table_text(rest)  # re-uses your existing helper

            # Save outputs
            Path("output/project_activities.json").write_text(
                json.dumps(activities_obj, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            Path("output/project_activities.md").write_text(
                md_table,
                encoding="utf-8",
            )

            # store in state (optional)
            self.state.activities_json = activities_obj
            self.state.activities_md = md_table

        except Exception as e:
            Path("output/activities_raw.txt").write_text(result.raw, encoding="utf-8")
            raise RuntimeError(f"Failed to parse activities output (JSON + markdown): {e}") from e

        print("Saved activities to: output/project_activities.json and output/project_activities.md")
        return self.state



def kickoff():
    """
    Run the research crew.
    """
    
    flow = RoadScheduleFlow()
    result = flow.kickoff()
    print("Flow finished. Final output:", result)
    return result

if __name__ == "__main__":
    flow = RoadScheduleFlow()
    flow.plot()
    result = flow.kickoff()
