#!/usr/bin/env python
import json
import os
from pathlib import Path

from pydantic import BaseModel

from crewai.flow.flow import Flow, listen, start
from rcp.crews.poem_crew.poem_crew import RCP_crew

def clear_output_dir(output_dir: str = "output"):
    path = Path(output_dir)
    if not path.exists():
        return
    for item in path.iterdir():
        if item.is_file():
            item.unlink()
        elif item.is_dir():
            import shutil
            shutil.rmtree(item)


class RoadFlowState(BaseModel):
    intake_path: str = ""
    intake: dict = {}
    road_json: str = ""
    ancillary_works_md: str = "" 


class RoadScheduleFlow(Flow[RoadFlowState]):

    @start()
    def load_intake(self):
        clear_output_dir("output")
        os.makedirs("output", exist_ok=True)

        default_path = Path(__file__).resolve().parent / "inputs" / "road_requirements.json"
        intake_path = os.getenv("INTAKE_JSON_PATH", str(default_path))

        self.state.intake_path = intake_path
        self.state.intake = json.loads(Path(intake_path).read_text(encoding="utf-8"))
        self.state.road_json = json.dumps(self.state.intake, indent=2)
        
        ancillary = self.state.intake.get("ancillary_works", []) or []
        # Make it easy for an LLM to consume in prompts
        self.state.ancillary_works_md = "\n".join([f"- {x}" for x in ancillary]) if ancillary else "- (none)"


        print(f"Loaded intake JSON from: {self.state.intake_path}")
        return self.state

    @listen(load_intake)
    def run_crew(self, state: RoadFlowState):
        inputs = {
            **state.intake,
            "road_json": state.road_json,
            "ancillary_works": state.intake.get("ancillary_works", []),
            "ancillary_works_md": state.ancillary_works_md,
            # CrewAI interpolates all task templates at kickoff time.
            # Provide this key up front for tasks that reference {activities_md}.
            "activities_md": "",
        }

        print("ANCILLARY WORKS MD:\n", inputs["ancillary_works_md"])
        result = RCP_crew().crew().kickoff(inputs=inputs)
        print("Single-agent crew finished.")
        print("Check output/ folder for markdown files.")

        return {
            "workflow_raw": result.raw,
        }




def kickoff():
    """
    Run the road scheduling flow.
    """
    flow = RoadScheduleFlow()
    flow.kickoff()
    flow.plot()
    print("Flow finished. Good job!")




