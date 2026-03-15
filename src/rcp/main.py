#!/usr/bin/env python
import argparse
import asyncio
import json
import os
import shutil
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from rcp.crews.poem_crew.poem_crew import RCP_crew
from rcp.crews.poem_crew.single_agent_crew import SingleAgentRcpCrew
from rcp.tools.combine_dependency_duration_tables import (
    combine_dependency_and_duration_tables,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUTPUT_DIR = PROJECT_ROOT / "output"
WORKFLOW_OUTPUT_ROOT = PROJECT_ROOT / "workflow_outputs"
WORKFLOW_MULTI = "multi"
WORKFLOW_SINGLE = "single"
WORKFLOW_BOTH = "both"
BENCHMARK_DIR = WORKFLOW_OUTPUT_ROOT / "benchmark"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _usage_to_dict(usage: Any) -> Dict[str, int]:
    if usage is None:
        return {
            "total_tokens": 0,
            "prompt_tokens": 0,
            "cached_prompt_tokens": 0,
            "completion_tokens": 0,
            "successful_requests": 0,
        }

    if hasattr(usage, "model_dump"):
        data = usage.model_dump()
    elif isinstance(usage, dict):
        data = usage
    else:
        data = {}

    return {
        "total_tokens": int(data.get("total_tokens", 0) or 0),
        "prompt_tokens": int(data.get("prompt_tokens", 0) or 0),
        "cached_prompt_tokens": int(data.get("cached_prompt_tokens", 0) or 0),
        "completion_tokens": int(data.get("completion_tokens", 0) or 0),
        "successful_requests": int(data.get("successful_requests", 0) or 0),
    }


def _sum_usage(values: List[Dict[str, int]]) -> Dict[str, int]:
    total = _usage_to_dict(None)
    for value in values:
        for key in total:
            total[key] += int(value.get(key, 0) or 0)
    return total


def _write_metrics_files(metrics: Dict[str, Any]) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    WORKFLOW_OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    metrics_path = OUTPUT_DIR / "run_metrics.json"
    metrics_path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")

    history_path = WORKFLOW_OUTPUT_ROOT / "run_metrics_history.jsonl"
    with history_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(metrics) + "\n")
    print(f"Appended run metrics to: {history_path}")


def _parse_markdown_table(markdown_text: str) -> List[Dict[str, str]]:
    lines = [line.strip() for line in markdown_text.splitlines() if line.strip()]
    table_lines = [line for line in lines if line.startswith("|") and line.endswith("|")]
    if len(table_lines) < 3:
        return []

    headers = [h.strip() for h in table_lines[0].strip("|").split("|")]
    rows: List[Dict[str, str]] = []
    for line in table_lines[2:]:
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < len(headers):
            cells += [""] * (len(headers) - len(cells))
        rows.append(dict(zip(headers, cells[: len(headers)])))
    return rows


def _extract_cpm_metrics(cpm_table_path: Path) -> Dict[str, int]:
    if not cpm_table_path.exists():
        return {
            "activities_count": 0,
            "activities_count_non_super": 0,
            "critical_yes_count": 0,
        }

    rows = _parse_markdown_table(cpm_table_path.read_text(encoding="utf-8"))
    activities_count = 0
    activities_count_non_super = 0
    critical_yes_count = 0

    for row in rows:
        activity_id = (row.get("Activity ID") or "").strip()
        if not activity_id:
            continue

        activities_count += 1
        if not activity_id.startswith("SUPER_"):
            activities_count_non_super += 1

        critical_value = (row.get("Critical?") or "").strip().upper()
        if critical_value == "YES":
            critical_yes_count += 1

    return {
        "activities_count": activities_count,
        "activities_count_non_super": activities_count_non_super,
        "critical_yes_count": critical_yes_count,
    }


def _stats(values: List[float]) -> Dict[str, float]:
    if not values:
        return {
            "n": 0,
            "mean": 0.0,
            "variance": 0.0,
            "std_dev": 0.0,
            "min": 0.0,
            "max": 0.0,
        }
    if len(values) == 1:
        value = float(values[0])
        return {
            "n": 1,
            "mean": value,
            "variance": 0.0,
            "std_dev": 0.0,
            "min": value,
            "max": value,
        }

    numeric_values = [float(v) for v in values]
    return {
        "n": len(numeric_values),
        "mean": float(statistics.fmean(numeric_values)),
        "variance": float(statistics.pvariance(numeric_values)),
        "std_dev": float(statistics.pstdev(numeric_values)),
        "min": float(min(numeric_values)),
        "max": float(max(numeric_values)),
    }


def _write_benchmark_reports(report: Dict[str, Any]) -> Dict[str, str]:
    BENCHMARK_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    latest_json = BENCHMARK_DIR / "benchmark_latest.json"
    timestamped_json = BENCHMARK_DIR / f"benchmark_{timestamp}.json"
    latest_md = BENCHMARK_DIR / "benchmark_latest.md"
    timestamped_md = BENCHMARK_DIR / f"benchmark_{timestamp}.md"

    payload = json.dumps(report, indent=2)
    latest_json.write_text(payload, encoding="utf-8")
    timestamped_json.write_text(payload, encoding="utf-8")

    lines = [
        "# Workflow Benchmark Summary",
        "",
        f"- Runs requested: {report['runs_requested']}",
        f"- Timestamp (UTC): {report['generated_at_utc']}",
        "",
    ]
    for workflow_name, stats_block in report["by_workflow"].items():
        lines.append(f"## {workflow_name}")
        lines.append(f"- Successful runs: {stats_block['successful_runs']}")
        lines.append(f"- Failed runs: {stats_block['failed_runs']}")
        lines.append("")
        lines.append("| Metric | Mean | Variance | Std Dev | Min | Max | n |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|")
        metric_keys = [
            ("activities_count", "Activities Count"),
            ("activities_count_non_super", "Activities Count (Non-SUPER)"),
            ("critical_yes_count", "Critical YES Count"),
            ("tokens_total", "Tokens Total"),
            ("tokens_prompt", "Tokens Prompt"),
            ("tokens_completion", "Tokens Completion"),
        ]
        for key, label in metric_keys:
            metric = stats_block["stats"][key]
            lines.append(
                f"| {label} | {metric['mean']:.4f} | {metric['variance']:.4f} | {metric['std_dev']:.4f} | {metric['min']:.4f} | {metric['max']:.4f} | {metric['n']} |"
            )
        lines.append("")

    markdown = "\n".join(lines).strip() + "\n"
    latest_md.write_text(markdown, encoding="utf-8")
    timestamped_md.write_text(markdown, encoding="utf-8")

    return {
        "latest_json": str(latest_json),
        "timestamped_json": str(timestamped_json),
        "latest_md": str(latest_md),
        "timestamped_md": str(timestamped_md),
    }


def clear_output_dir(output_dir: Path = OUTPUT_DIR) -> None:
    if not output_dir.exists():
        return
    for item in output_dir.iterdir():
        if item.is_file():
            item.unlink()
        elif item.is_dir():
            shutil.rmtree(item)


def clear_metrics_history() -> None:
    WORKFLOW_OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    history_path = WORKFLOW_OUTPUT_ROOT / "run_metrics_history.jsonl"
    if history_path.exists():
        history_path.unlink()
        print(f"Cleared metrics history: {history_path}")


def load_inputs() -> Dict[str, Any]:
    default_path = Path(__file__).resolve().parent / "inputs" / "road_requirements.json"
    intake_path = Path(os.getenv("INTAKE_JSON_PATH", str(default_path)))
    intake = json.loads(intake_path.read_text(encoding="utf-8"))
    ancillary = intake.get("ancillary_works", []) or []

    inputs = dict(intake)
    inputs["road_json"] = json.dumps(intake, indent=2)
    inputs["ancillary_works"] = ancillary
    inputs["ancillary_works_md"] = (
        "\n".join([f"- {item}" for item in ancillary]) if ancillary else "- (none)"
    )

    print(f"Loaded intake JSON from: {intake_path}")
    print("ANCILLARY WORKS MD:\n", inputs["ancillary_works_md"])
    return inputs


async def run_multi_agent_workflow(inputs: Dict[str, Any]) -> Dict[str, Any]:
    core_result = RCP_crew().core_crew().kickoff(inputs=inputs)
    print("Core crew finished.")

    phased_activities_md = Path("output/project_activities_phased.md").read_text(
        encoding="utf-8"
    )
    activities_md = Path("output/project_activities.md").read_text(encoding="utf-8")
    downstream_inputs_phased = {**inputs, "phased_activities_md": phased_activities_md}
    downstream_inputs = {**inputs, "activities_md": activities_md}

    dependency_task = asyncio.to_thread(
        RCP_crew().dependency_crew().kickoff, inputs=downstream_inputs_phased
    )
    duration_task = asyncio.to_thread(
        RCP_crew().duration_crew().kickoff, inputs=downstream_inputs
    )
    materials_task = asyncio.to_thread(
        RCP_crew().materials_crew().kickoff, inputs=downstream_inputs
    )
    resource_task = asyncio.to_thread(
        RCP_crew().resource_crew().kickoff, inputs=downstream_inputs
    )

    dependency_result, duration_result, materials_result, resource_result = (
        await asyncio.gather(
            dependency_task,
            duration_task,
            materials_task,
            resource_task,
        )
    )

    dependency_md = Path("output/project_dependencies.md").read_text(encoding="utf-8")
    duration_md = Path("output/project_activity_durations.md").read_text(encoding="utf-8")
    combined_md = combine_dependency_and_duration_tables(
        dependency_md=dependency_md,
        duration_md=duration_md,
    )
    Path("output/project_dependencies_durations_combined.md").write_text(
        combined_md, encoding="utf-8"
    )
    cpm_inputs = {**inputs, "combined_schedule_md": combined_md}
    cpm_result = await asyncio.to_thread(RCP_crew().cpm_crew().kickoff, inputs=cpm_inputs)

    per_crew_usage = {
        "core": _usage_to_dict(getattr(core_result, "token_usage", None)),
        "dependency": _usage_to_dict(getattr(dependency_result, "token_usage", None)),
        "duration": _usage_to_dict(getattr(duration_result, "token_usage", None)),
        "materials": _usage_to_dict(getattr(materials_result, "token_usage", None)),
        "resource": _usage_to_dict(getattr(resource_result, "token_usage", None)),
        "cpm": _usage_to_dict(getattr(cpm_result, "token_usage", None)),
    }

    return {
        "core_raw": core_result.raw,
        "durations_raw": duration_result.raw,
        "materials_raw": materials_result.raw,
        "resource_raw": resource_result.raw,
        "dependency_raw": dependency_result.raw,
        "cpm_raw": cpm_result.raw,
        "_token_usage": {
            "per_crew": per_crew_usage,
            "total": _sum_usage(list(per_crew_usage.values())),
        },
    }


def run_single_agent_workflow(inputs: Dict[str, Any]) -> Dict[str, Any]:
    workflow_inputs = {**inputs, "activities_md": ""}
    result = SingleAgentRcpCrew().crew().kickoff(inputs=workflow_inputs)
    crew_usage = _usage_to_dict(getattr(result, "token_usage", None))
    return {
        "workflow_raw": result.raw,
        "_token_usage": {
            "per_crew": {"single_crew": crew_usage},
            "total": crew_usage,
        },
    }


def snapshot_output(workflow: str) -> Path:
    WORKFLOW_OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    workflow_dir = WORKFLOW_OUTPUT_ROOT / workflow
    if workflow_dir.exists():
        shutil.rmtree(workflow_dir)
    if OUTPUT_DIR.exists():
        shutil.copytree(OUTPUT_DIR, workflow_dir)
    else:
        workflow_dir.mkdir(parents=True, exist_ok=True)
    return workflow_dir


def run_one_workflow(workflow: str, inputs: Dict[str, Any]) -> Dict[str, Any]:
    clear_output_dir()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    WORKFLOW_OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    print(f"Running workflow: {workflow}")
    started_at = _utc_now_iso()
    started_ts = time.time()

    output_dir: Path
    try:
        if workflow == WORKFLOW_MULTI:
            result = asyncio.run(run_multi_agent_workflow(inputs))
        elif workflow == WORKFLOW_SINGLE:
            result = run_single_agent_workflow(inputs)
        else:
            raise ValueError(f"Unsupported workflow: {workflow}")

        token_usage = result.get("_token_usage", {"per_crew": {}, "total": _usage_to_dict(None)})
        finished_at = _utc_now_iso()
        metrics = {
            "workflow": workflow,
            "status": "success",
            "started_at_utc": started_at,
            "finished_at_utc": finished_at,
            "duration_seconds": round(time.time() - started_ts, 3),
            "token_usage": token_usage,
        }
        _write_metrics_files(metrics)

        output_dir = snapshot_output(workflow)
        print(f"Saved {workflow} outputs to: {output_dir}")
        return {
            "workflow": workflow,
            "output_dir": str(output_dir),
            "result": result,
            "metrics": metrics,
        }
    except Exception as exc:
        finished_at = _utc_now_iso()
        metrics = {
            "workflow": workflow,
            "status": "failed",
            "started_at_utc": started_at,
            "finished_at_utc": finished_at,
            "duration_seconds": round(time.time() - started_ts, 3),
            "error": str(exc),
            "token_usage": {"per_crew": {}, "total": _usage_to_dict(None)},
        }
        _write_metrics_files(metrics)

        # Preserve partial outputs for debugging when a workflow fails mid-run.
        output_dir = snapshot_output(f"{workflow}_failed")
        print(f"Saved partial {workflow} outputs to: {output_dir}")
        raise


def run_selected_workflows(workflow: str) -> List[Dict[str, Any]]:
    clear_metrics_history()
    inputs = load_inputs()
    if workflow == WORKFLOW_BOTH:
        run_list = [WORKFLOW_MULTI, WORKFLOW_SINGLE]
    elif workflow in {WORKFLOW_MULTI, WORKFLOW_SINGLE}:
        run_list = [workflow]
    else:
        raise ValueError(f"Unsupported workflow mode: {workflow}")

    summaries = [run_one_workflow(name, inputs) for name in run_list]
    print("Completed workflow run(s).")
    for item in summaries:
        print(f"- {item['workflow']}: {item['output_dir']}")
    print(f"Latest raw files remain in: {OUTPUT_DIR.resolve()}")
    return summaries


def benchmark_workflows(runs: int = 10, workflow: str = WORKFLOW_BOTH) -> Dict[str, Any]:
    if runs <= 0:
        raise ValueError("runs must be greater than 0")

    clear_metrics_history()

    if workflow == WORKFLOW_BOTH:
        run_list = [WORKFLOW_MULTI, WORKFLOW_SINGLE]
    elif workflow in {WORKFLOW_MULTI, WORKFLOW_SINGLE}:
        run_list = [workflow]
    else:
        raise ValueError(f"Unsupported workflow mode: {workflow}")

    inputs = load_inputs()
    run_records: List[Dict[str, Any]] = []
    for run_index in range(1, runs + 1):
        print(f"Benchmark iteration {run_index}/{runs}")
        for workflow_name in run_list:
            try:
                summary = run_one_workflow(workflow_name, inputs)
                output_dir = Path(summary["output_dir"])
                cpm_metrics = _extract_cpm_metrics(output_dir / "project_CPM_table.md")
                token_total = summary["metrics"]["token_usage"]["total"]
                run_records.append(
                    {
                        "run_index": run_index,
                        "workflow": workflow_name,
                        "status": "success",
                        "output_dir": str(output_dir),
                        "activities_count": cpm_metrics["activities_count"],
                        "activities_count_non_super": cpm_metrics["activities_count_non_super"],
                        "critical_yes_count": cpm_metrics["critical_yes_count"],
                        "tokens_total": int(token_total.get("total_tokens", 0)),
                        "tokens_prompt": int(token_total.get("prompt_tokens", 0)),
                        "tokens_completion": int(token_total.get("completion_tokens", 0)),
                    }
                )
            except Exception as exc:
                run_records.append(
                    {
                        "run_index": run_index,
                        "workflow": workflow_name,
                        "status": "failed",
                        "error": str(exc),
                    }
                )
                print(f"Benchmark run failed for {workflow_name}: {exc}")

    by_workflow: Dict[str, Any] = {}
    for workflow_name in run_list:
        records = [r for r in run_records if r["workflow"] == workflow_name]
        successes = [r for r in records if r["status"] == "success"]
        failures = [r for r in records if r["status"] == "failed"]

        by_workflow[workflow_name] = {
            "successful_runs": len(successes),
            "failed_runs": len(failures),
            "stats": {
                "activities_count": _stats([r["activities_count"] for r in successes]),
                "activities_count_non_super": _stats(
                    [r["activities_count_non_super"] for r in successes]
                ),
                "critical_yes_count": _stats([r["critical_yes_count"] for r in successes]),
                "tokens_total": _stats([r["tokens_total"] for r in successes]),
                "tokens_prompt": _stats([r["tokens_prompt"] for r in successes]),
                "tokens_completion": _stats([r["tokens_completion"] for r in successes]),
            },
        }

    report = {
        "generated_at_utc": _utc_now_iso(),
        "runs_requested": runs,
        "workflow_mode": workflow,
        "by_workflow": by_workflow,
        "run_records": run_records,
    }
    report_paths = _write_benchmark_reports(report)
    report["report_paths"] = report_paths

    print("Benchmark completed.")
    print(f"- JSON: {report_paths['latest_json']}")
    print(f"- Markdown: {report_paths['latest_md']}")
    return report


def kickoff() -> List[Dict[str, Any]]:
    """Backward-compatible default entrypoint: run the multi-agent workflow only."""
    return run_selected_workflows(WORKFLOW_MULTI)


def run_multi() -> List[Dict[str, Any]]:
    return run_selected_workflows(WORKFLOW_MULTI)


def run_single() -> List[Dict[str, Any]]:
    return run_selected_workflows(WORKFLOW_SINGLE)


def run_both() -> List[Dict[str, Any]]:
    return run_selected_workflows(WORKFLOW_BOTH)


def benchmark_10() -> Dict[str, Any]:
    return benchmark_workflows(runs=10, workflow=WORKFLOW_BOTH)


def plot() -> None:
    print("Plot is not implemented for the new workflow runner.")


def run_with_trigger() -> List[Dict[str, Any]]:
    return kickoff()


def cli() -> None:
    parser = argparse.ArgumentParser(
        description="Run road project workflows: multi-agent, one-agent, or both."
    )
    parser.add_argument(
        "--workflow",
        choices=[WORKFLOW_MULTI, WORKFLOW_SINGLE, WORKFLOW_BOTH],
        default=WORKFLOW_BOTH,
        help="Workflow mode to execute.",
    )
    args = parser.parse_args()
    run_selected_workflows(args.workflow)


def benchmark_cli() -> None:
    parser = argparse.ArgumentParser(
        description="Benchmark workflows and compute consistency/token statistics."
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=10,
        help="Number of benchmark iterations.",
    )
    parser.add_argument(
        "--workflow",
        choices=[WORKFLOW_MULTI, WORKFLOW_SINGLE, WORKFLOW_BOTH],
        default=WORKFLOW_BOTH,
        help="Workflow mode to benchmark.",
    )
    args = parser.parse_args()
    benchmark_workflows(runs=args.runs, workflow=args.workflow)


if __name__ == "__main__":
    cli()




