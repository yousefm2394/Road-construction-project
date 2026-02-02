#!/usr/bin/env python
import json
import os
from pathlib import Path

from pydantic import BaseModel
import asyncio

from crewai.flow.flow import Flow, listen, start
from rcp.crews.poem_crew.poem_crew import RCP_crew
from rcp.tools.combine_dependency_duration_tables import main as combine_main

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
    async def run_crew(self, state: RoadFlowState):
        inputs = {**state.intake, "road_json": state.road_json,"ancillary_works": state.intake.get("ancillary_works", []),
    "ancillary_works_md": state.ancillary_works_md,}

        # 1) core: milestones + activities
        print("ANCILLARY WORKS MD:\n", inputs["ancillary_works_md"])
        core_result = RCP_crew().core_crew().kickoff(inputs=inputs)
        print("Core crew finished.")

        
        phased_activities_path = Path("output/project_activities_phased.md")
        phased_activities_md = phased_activities_path.read_text(encoding="utf-8")
        downstream_inputs_phased = {**inputs, "phased_activities_md": phased_activities_md}
        
        activities_path = Path("output/project_activities.md")
        activities_md = activities_path.read_text(encoding="utf-8")
        downstream_inputs = {**inputs, "activities_md": activities_md}

        dependency_task = asyncio.to_thread(RCP_crew().dependency_crew().kickoff, inputs=downstream_inputs_phased)
        duration_task = asyncio.to_thread(RCP_crew().duration_crew().kickoff, inputs=downstream_inputs)
        materials_task = asyncio.to_thread(RCP_crew().materials_crew().kickoff, inputs=downstream_inputs)
        resource_task = asyncio.to_thread(RCP_crew().resource_crew().kickoff, inputs=downstream_inputs)

        dependency_result, duration_result, materials_result,resource_result = await asyncio.gather(dependency_task, duration_task, materials_task,resource_task)

        dependency_md = Path("output/project_dependencies.md").read_text(encoding="utf-8")
        duration_md = Path("output/project_activity_durations.md").read_text(encoding="utf-8")
        combine_main()
        combined_md = Path("output/project_dependencies_durations_combined.md").read_text(encoding="utf-8")
        cpm_inputs = {**inputs, "combined_schedule_md": combined_md}
        cpm_result = await asyncio.to_thread(RCP_crew().cpm_crew().kickoff, inputs=cpm_inputs)



        

        # print("Durations raw output:\n", duration_result.raw)
        # print("Materials raw output:\n", materials_result.raw)
        print("Check output/ folder for markdown files.")

        return {
            "core_raw": core_result.raw,
            "durations_raw": duration_result.raw,
            "materials_raw": materials_result.raw,
            "resource_raw": resource_result.raw,
            "dependency_raw": dependency_result.raw,
            "cpm_raw": cpm_result.raw,
        }




def kickoff():
    """
    Run the road scheduling flow.
    """
    flow = RoadScheduleFlow()
    flow.kickoff()
    flow.plot()
    print("Flow finished. Good job!")




