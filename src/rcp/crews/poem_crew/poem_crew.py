from typing import List

from crewai import Agent, Crew, Process, Task
from crewai.project import CrewBase, agent, crew, task
from crewai.agents.agent_builder.base_agent import BaseAgent


# from rcp.tools import phase_by_length
from rcp.tools.dot_generator import generate_dot_from_cpm
from rcp.tools.graphviz_renderer import render_dot_to_svg
from rcp.tools.phase_by_length import phase_activities_by_length
from rcp.tools.phase_by_length import phase_resources_by_length
from rcp.tools.phase_by_length import phase_materials_by_length
from rcp.tools.dependency_generator import build_dependencies_by_milestone
from rcp.tools.phase_by_length import phase_duration_by_length
from rcp.tools.cpm_calculator import compute_cpm_table

@CrewBase
class RCP_crew:
    """Road Construction Scheduling crew (milestones, activities, durations, CPM)"""


    agents_config = "config/agents.yaml"

    tasks_config = "config/tasks.yaml"
    @agent
    def senior_manager(self) -> Agent:
        return Agent(
            config=self.agents_config["senior_manager"],
            verbose=True,
        )

    @task
    def propose_milestones(self) -> Task:
        return Task(
            config=self.tasks_config["propose_milestones"],
        )
    
    @agent
    def general_manager(self) -> Agent:
        return Agent(
            config=self.agents_config["general_manager"],
            verbose=True,
        )

    @task
    def propose_activities(self) -> Task:
        return Task(
            config=self.tasks_config["propose_activities"],
            context=[self.propose_milestones()],
        )

    @agent
    def dependency_manager(self) -> Agent:
        return Agent(
            config=self.agents_config["dependency_manager"],
            verbose=True,
        )

    @task
    def sequencing_task(self) -> Task:
        return Task(
            config=self.tasks_config["sequencing_task"],
            tools=[build_dependencies_by_milestone],
        )

    @agent
    def duration_manager(self) -> Agent:
        return Agent(
            config=self.agents_config["duration_manager"],
            verbose=True,
            tools=[phase_duration_by_length],
        )

    @task
    def estimate_durations(self) -> Task:
        return Task(
            config=self.tasks_config["estimate_durations"],
            context=[self.sequencing_task()],
        )

    @task
    def estimate_durations_phased(self) -> Task:
        return Task(
            config=self.tasks_config["estimate_durations_phased"],
            context=[self.sequencing_task()],
        )

    @agent
    def materials_manager(self) -> Agent:
        return Agent(
            config=self.agents_config["materials_manager"],
            verbose=True,
        )

    @task
    def estimate_materials(self) -> Task:
        return Task(
            config=self.tasks_config["estimate_materials"],
        )

    @task
    def phase_materials(self) -> Task:
        return Task(
        config=self.tasks_config["phase_materials"],
        tools=[phase_materials_by_length],
    )

    @agent
    def resource_manager(self) -> Agent:
        return Agent(
            config=self.agents_config["resource_manager"],
            verbose=True,
        )

    @task
    def estimate_resources(self) -> Task:
        return Task(
            config=self.tasks_config["estimate_resources"],
        )

    @task
    def phase_resources(self) -> Task:
        return Task(
        config=self.tasks_config["phase_resources"],
        tools=[phase_resources_by_length],
    )
    
    @agent
    def productivity_agent(self) -> Agent:
        return Agent(
            config=self.agents_config["productivity_agent"],
            verbose=True,
        )

    @task
    def estimate_productivity_rates(self) -> Task:
        return Task(
            config=self.tasks_config["estimate_productivity_rates"],
            context=[self.estimate_resources()]
        )

    @agent
    def network_manager(self) -> Agent:
        return Agent(
            config=self.agents_config["network_manager"],
            tools=[compute_cpm_table],
            verbose=True,
        )

    @task
    def check_combined_schedule(self) -> Task:
        return Task(
            config=self.tasks_config["check_combined_schedule"],
        )

    @task
    def CPM_table(self) -> Task:
        return Task(
            config=self.tasks_config["CPM_table"],
            # context=[self.estimate_durations()],
        )

    @agent
    def drafting_manager(self) -> Agent:
        return Agent(
            config=self.agents_config["drafting_manager"],
            verbose=True,
            tools=[generate_dot_from_cpm,render_dot_to_svg], 
        )

    @task
    def draft_network_diagram(self) -> Task:
        return Task(
            config=self.tasks_config["draft_network_diagram"],
            context=[self.CPM_table()],
        )

    @agent
    def phasing_manager(self) -> Agent:
        return Agent(
            config=self.agents_config["phasing_manager"],
            verbose=True,
            tools=[phase_activities_by_length],
        )

    @task
    def phase_project_activities(self) -> Task:
        return Task(
            config=self.tasks_config["phase_project_activities"],
            context=[self.propose_activities()],
        )


    # 1) core crew: milestones -> activities
    @crew
    def core_crew(self) -> Crew:
        return Crew(
            agents=[self.senior_manager(), self.general_manager(), self.phasing_manager()],
            tasks=[self.propose_milestones(), self.propose_activities(), self.phase_project_activities()],
            process=Process.sequential,
            verbose=True,
        )

    # 2) durations crew: uses activities table already written to output_file

    @crew
    def duration_crew(self) -> Crew:
        return Crew(
            agents=[self.duration_manager()],
            tasks=[self.estimate_durations(), self.estimate_durations_phased()],
            process=Process.sequential,
            verbose=True,
        )


    @crew
    def dependency_crew(self) -> Crew:
        return Crew(
            agents=[self.dependency_manager()],
            tasks=[self.sequencing_task()],
            process=Process.sequential,
            verbose=True,
        )


    # 3) materials crew
    @crew
    def materials_crew(self) -> Crew:
        return Crew(
            agents=[self.materials_manager()],
            tasks=[self.estimate_materials(),self.phase_materials()],
            process=Process.sequential,
            verbose=True,
        )


    @crew
    def cpm_crew(self) -> Crew:
        return Crew(
            agents=[self.network_manager(), self.drafting_manager()],
            tasks=[self.CPM_table(),self.draft_network_diagram()],
            process=Process.sequential,
            verbose=True,
        )

    @crew
    def resource_crew(self) -> Crew:
        return Crew(
            agents=[self.resource_manager(),self.productivity_agent()],
            tasks=[self.estimate_resources(),self.phase_resources(),self.estimate_productivity_rates()],
            process=Process.sequential,
            verbose=True,
        )

