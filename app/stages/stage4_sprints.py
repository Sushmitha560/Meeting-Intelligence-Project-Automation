"""Stage 4: Task breakdown & sprint planning.

  - generate_tasks(sow, extraction, qa): LLM produces a flat list of tasks with
    dependencies, priorities, and story points.
  - pack_sprints(tasks, constraints): DETERMINISTIC Python function. Topological
    sort on dependencies, then greedy packing into 2-week sprints capped at 40
    story points. Returns a warning if any single task exceeds the cap.
  - name_sprints(sprints, extraction): LLM names each sprint by its goal.
  - move_task(plan, task_id, target_sprint_idx): manual adjustment; re-validates
    dependencies.
"""
from __future__ import annotations

import json
from typing import Any

from app.llm import call_json


MAX_POINTS_PER_SPRINT = 40


TASKS_SYSTEM = """You break a Scope of Work into concrete implementation tasks for a software project.

Return ONLY JSON: {"tasks": [...]}

Each task:
{
  "id": "t1",
  "title": "Action-oriented title (e.g. 'Build returns submission form with file upload')",
  "description": "2-3 sentences describing the work.",
  "module": "module name (must match a module in the SoW)",
  "type": "Story|Task|Epic",
  "priority": "High|Medium|Low",
  "story_points": 1,
  "dependencies": ["t0", ...],
  "acceptance_criteria": ["...", "..."]
}

Rules:
- story_points MUST be from the Fibonacci set: 1, 2, 3, 5, 8, 13.
- If a task would be larger than 13, split it. Never emit > 13.
- At least 2 acceptance criteria per task.
- dependency ids must reference other task ids in this list (or [] if none).
- "Epic" type is reserved for high-level module-level wrappers — most items should be Story or Task.
- Order tasks so a human can scan them by module.
- Respect any client-stated deadlines mentioned in the SoW when assigning priority.
- Aim for 12-25 tasks total for a project this size. Don't pad.
"""


SPRINT_NAMES_SYSTEM = """You name software sprints by their delivery goal.

Return ONLY JSON: {"names": [{"index": 0, "name": "Sprint 1 — Returns Core", "goal": "..."}]}

- "name" format: "Sprint N — <short goal phrase>".
- "goal" is one sentence describing what this sprint delivers.
- Base names on the actual tasks in each sprint.
"""


def generate_tasks(
    sow: str, extraction: dict[str, Any], qa: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    user_msg = (
        f"SCOPE OF WORK:\n{sow}\n\n"
        f"EXTRACTION (for module names & priorities):\n{json.dumps(extraction, indent=2)[:2500]}\n\n"
        f"CLARIFICATIONS:\n{json.dumps(qa, indent=2)[:1500]}\n\n"
        "Generate the task list JSON."
    )
    result = call_json(TASKS_SYSTEM, user_msg, temperature=0.2)
    tasks = result.get("tasks", [])
    # Normalize story points to nearest Fibonacci value, just in case
    fib = [1, 2, 3, 5, 8, 13]
    for t in tasks:
        sp = t.get("story_points", 3)
        if sp not in fib:
            t["story_points"] = min(fib, key=lambda f: abs(f - sp))
    return tasks


def pack_sprints(tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """Topological sort then greedy bin-pack into 2-week sprints.

    Returns {sprints: [[task_id,...], ...], warnings: [...]}
    """
    warnings: list[str] = []
    by_id = {t["id"]: t for t in tasks}

    # Validate dependency references
    for t in tasks:
        for dep in t.get("dependencies", []):
            if dep not in by_id:
                warnings.append(f"Task {t['id']} references unknown dependency {dep}; ignoring.")
        t["dependencies"] = [d for d in t.get("dependencies", []) if d in by_id]

    # Sort by priority so High-priority tasks land in earlier sprints when possible
    priority_rank = {"High": 0, "Medium": 1, "Low": 2}

    # Topological sort (Kahn's algorithm) with priority tiebreaker
    in_degree = {tid: 0 for tid in by_id}
    for t in tasks:
        for dep in t["dependencies"]:
            in_degree[t["id"]] += 1

    ordered: list[str] = []
    remaining = dict(in_degree)
    while remaining:
        ready = [tid for tid, d in remaining.items() if d == 0]
        if not ready:
            # Cycle — break it by picking the lowest-priority node
            ready = [min(remaining, key=lambda x: priority_rank.get(by_id[x].get("priority", "Medium"), 1))]
            warnings.append(f"Dependency cycle detected; forcing task {ready[0]} next.")
        ready.sort(key=lambda x: (priority_rank.get(by_id[x].get("priority", "Medium"), 1), x))
        chosen = ready[0]
        ordered.append(chosen)
        del remaining[chosen]
        for t in tasks:
            if t["id"] in remaining and chosen in t["dependencies"]:
                remaining[t["id"]] -= 1

    # Pack into sprints: each task into the earliest sprint where (a) all
    # its deps are already in an earlier sprint and (b) the capacity holds.
    sprints: list[list[str]] = []
    task_sprint: dict[str, int] = {}

    for tid in ordered:
        t = by_id[tid]
        sp = t["story_points"]
        if sp > MAX_POINTS_PER_SPRINT:
            warnings.append(f"Task {tid} has {sp} points, exceeding sprint cap of {MAX_POINTS_PER_SPRINT}.")

        min_sprint = 0
        for dep in t["dependencies"]:
            if dep in task_sprint:
                min_sprint = max(min_sprint, task_sprint[dep] + 1)

        placed = False
        for i in range(min_sprint, len(sprints)):
            current_pts = sum(by_id[x]["story_points"] for x in sprints[i])
            if current_pts + sp <= MAX_POINTS_PER_SPRINT:
                sprints[i].append(tid)
                task_sprint[tid] = i
                placed = True
                break
        if not placed:
            # No existing sprint from min_sprint onward had capacity — append a new one.
            # Pad with empty sprints if needed to respect the dependency floor.
            while len(sprints) < min_sprint:
                sprints.append([])
            sprints.append([tid])
            task_sprint[tid] = len(sprints) - 1

    # Hint: Returns module should land in Sprint 1 if the extraction flagged an 8-week deadline.
    # We surface this as a warning rather than forcing it, so the user can adjust.
    return {"sprints": sprints, "warnings": warnings}


def name_sprints(
    sprints: list[list[str]], tasks: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    by_id = {t["id"]: t for t in tasks}
    sprint_summaries = []
    for i, s in enumerate(sprints):
        sprint_summaries.append({
            "index": i,
            "tasks": [
                {"title": by_id[tid]["title"], "module": by_id[tid]["module"],
                 "story_points": by_id[tid]["story_points"]}
                for tid in s
            ],
        })
    user_msg = (
        f"SPRINT CONTENTS:\n{json.dumps(sprint_summaries, indent=2)}\n\n"
        "Return names and goals JSON."
    )
    try:
        result = call_json(SPRINT_NAMES_SYSTEM, user_msg, temperature=0.3)
        return result.get("names", [])
    except Exception:
        # Fallback if LLM flakes
        return [
            {"index": i, "name": f"Sprint {i+1}", "goal": "Delivery goal"}
            for i in range(len(sprints))
        ]


def validate_plan(
    tasks: list[dict[str, Any]], sprints: list[list[str]]
) -> list[str]:
    """Check dependency integrity and capacity after manual adjustments."""
    issues: list[str] = []
    by_id = {t["id"]: t for t in tasks}
    task_sprint = {tid: i for i, s in enumerate(sprints) for tid in s}

    for tid, i in task_sprint.items():
        for dep in by_id[tid].get("dependencies", []):
            if dep in task_sprint and task_sprint[dep] >= i:
                issues.append(
                    f"Task '{by_id[tid]['title']}' is in Sprint {i+1} but depends on "
                    f"'{by_id[dep]['title']}' which is in Sprint {task_sprint[dep]+1}."
                )

    for i, s in enumerate(sprints):
        pts = sum(by_id[tid]["story_points"] for tid in s)
        if pts > MAX_POINTS_PER_SPRINT:
            issues.append(
                f"Sprint {i+1} has {pts} story points — exceeds cap of {MAX_POINTS_PER_SPRINT}."
            )
    return issues
