from pathlib import Path
from subprocess import run
from crewai.tools import tool


@tool("render_dot_to_svg")
def render_dot_to_svg(
    dot_path: str = "rcp/output/project_network_diagram.dot",
    svg_path: str = "rcp/output/project_network_diagram.svg",
) -> str:
    """Render a Graphviz DOT file to an SVG file using the `dot` executable."""
    dot_path = str(Path(dot_path).resolve())
    svg_path = str(Path(svg_path).resolve())
    Path(svg_path).parent.mkdir(parents=True, exist_ok=True)

    run(["dot", "-Tsvg", dot_path, "-o", svg_path], check=True)
    return f"SVG rendered to {svg_path}"


if __name__ == "__main__":
    print("Running renderer...")
    result = render_dot_to_svg.run(
        dot_path = "output/project_network_diagram.dot",
        svg_path = "output/project_network_diagram.svg",
    )
    print(result)


