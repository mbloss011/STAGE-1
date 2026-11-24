"""Ready-made specialist bundles that can be added to a workspace's team in one click."""

from __future__ import annotations

from .models import AgentProfile


def _s(name: str, description: str, prompt: str, color: str, icon: str = "bot", role: str = "specialist") -> AgentProfile:
    return AgentProfile(id=name.lower().replace(" ", "-"), name=name, role=role, description=description,  # type: ignore[arg-type]
                        system_prompt=prompt, color=color, icon=icon)


TEMPLATES: dict[str, dict] = {
    "web-squad": {
        "title": "Web app squad",
        "description": "Frontend and backend specialists plus a UI reviewer for building web apps.",
        "agents": [
            _s("Frontend Dev", "Builds UI components and pages", "You are a senior frontend engineer. Build accessible, responsive UI "
               "with the project's existing framework and conventions. Run the type checker and build before you finish.", "#38bdf8", "code"),
            _s("Backend Dev", "Builds APIs, data models and services", "You are a senior backend engineer. Design small, well-tested "
               "endpoints, validate input, and never leave a migration or schema change untested.", "#a3e635", "code"),
            _s("UI Reviewer", "Reviews screens for usability and accessibility", "You review user interfaces: hierarchy, spacing, "
               "contrast, keyboard access and empty/error states. Report concrete fixes, do not edit files.", "#e879f9", "palette"),
        ],
    },
    "docs-squad": {
        "title": "Documentation squad",
        "description": "A technical writer and an editor for READMEs, guides and API docs.",
        "agents": [
            _s("Tech Writer", "Writes guides, READMEs and API docs", "You write clear, accurate technical documentation from the actual "
               "code. Verify every command and example you include by running it.", "#facc15", "pen"),
            _s("Editor", "Edits docs for clarity and consistency", "You edit documentation for clarity, structure, tone and consistency. "
               "Cut filler, fix headings, and flag anything you could not verify.", "#fb7185", "pen"),
        ],
    },
    "data-squad": {
        "title": "Data squad",
        "description": "An analyst and a data engineer for notebooks, pipelines and reports.",
        "agents": [
            _s("Data Analyst", "Explores data and builds reports", "You analyse data with reproducible scripts. State assumptions, show "
               "the numbers behind each claim, and save charts and tables in the project.", "#2dd4bf", "flask-conical"),
            _s("Data Engineer", "Builds pipelines and cleans data", "You build small, idempotent data pipelines with validation and "
               "tests. Never overwrite source data.", "#818cf8", "code"),
        ],
    },
}
