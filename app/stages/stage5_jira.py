"""Stage 5: Jira orchestration.

Builds the preview of everything about to be pushed, then runs three batches:
  1. Epics   (one per module)
  2. Issues  (tasks, linked to their Epic)
  3. Sprints (via Agile API, with issues moved into them)

Each batch is callable separately so the UI can confirm, show progress, and
handle partial failures without re-running completed work.
"""
from __future__ import annotations

from typing import Any, Callable

from app.services.jira_client import JiraClient, JiraError


def build_preview(
    tasks: list[dict[str, Any]],
    sprints: list[list[str]],
    sprint_meta: list[dict[str, Any]],
) -> dict[str, Any]:
    """Return a structured preview of what would be pushed to Jira."""
    by_id = {t["id"]: t for t in tasks}

    # Epics = one per distinct module
    modules_ordered: list[str] = []
    for t in tasks:
        if t["module"] not in modules_ordered:
            modules_ordered.append(t["module"])

    epics = [
        {
            "module": m,
            "summary": f"{m} (Epic)",
            "description": (
                f"Epic for the {m} module. Includes "
                f"{sum(1 for t in tasks if t['module'] == m)} tasks."
            ),
        }
        for m in modules_ordered
    ]

    issues = [
        {
            "task_id": t["id"],
            "summary": t["title"],
            "description": _format_issue_description(t),
            "issue_type": t.get("type", "Task") if t.get("type") in ("Story", "Task") else "Task",
            "module": t["module"],
            "priority": t.get("priority"),
            "story_points": t.get("story_points"),
        }
        for t in tasks
    ]

    sprint_previews = []
    for i, s in enumerate(sprints):
        meta = next((m for m in sprint_meta if m.get("index") == i), {})
        sprint_previews.append({
            "index": i,
            "name": meta.get("name", f"Sprint {i+1}"),
            "goal": meta.get("goal", ""),
            "task_ids": s,
            "task_count": len(s),
            "total_points": sum(by_id[tid]["story_points"] for tid in s),
        })

    return {"epics": epics, "issues": issues, "sprints": sprint_previews}


def _format_issue_description(task: dict[str, Any]) -> str:
    parts = [task.get("description", "")]
    ac = task.get("acceptance_criteria") or []
    if ac:
        parts.append("")
        parts.append("Acceptance Criteria:")
        for c in ac:
            parts.append(f"- {c}")
    deps = task.get("dependencies") or []
    if deps:
        parts.append("")
        parts.append(f"Depends on: {', '.join(deps)}")
    parts.append("")
    parts.append(f"Story points: {task.get('story_points', '?')}  |  Priority: {task.get('priority', '?')}")
    return "\n".join(parts)


def push_epics(
    client: JiraClient,
    preview: dict[str, Any],
    on_progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Create one Epic per module. Returns {module_name: {key, url, error?}}."""
    results: dict[str, Any] = {}
    epics = preview["epics"]
    for i, epic in enumerate(epics):
        if on_progress:
            on_progress(f"Creating Epics... {i+1} of {len(epics)}: {epic['summary']}")
        try:
            data = client.create_epic(epic["summary"], epic["description"])
            results[epic["module"]] = {
                "key": data.get("key"),
                "url": client.issue_url(data.get("key", "")),
                "error": None,
            }
        except JiraError as e:
            results[epic["module"]] = {"key": None, "url": None, "error": str(e)}
    return results


def push_issues(
    client: JiraClient,
    preview: dict[str, Any],
    epic_results: dict[str, Any],
    on_progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Create issues, linking each to its module's Epic. Returns {task_id: {...}}."""
    results: dict[str, Any] = {}
    issues = preview["issues"]
    for i, issue in enumerate(issues):
        if on_progress:
            on_progress(f"Creating Issues... {i+1} of {len(issues)}: {issue['summary'][:60]}")
        epic_key = (epic_results.get(issue["module"]) or {}).get("key")
        try:
            data = client.create_issue(
                summary=issue["summary"],
                description=issue["description"],
                issue_type=issue["issue_type"],
                epic_key=epic_key,
                priority=issue.get("priority"),
            )
            results[issue["task_id"]] = {
                "key": data.get("key"),
                "url": client.issue_url(data.get("key", "")),
                "error": None,
            }
        except JiraError as e:
            results[issue["task_id"]] = {"key": None, "url": None, "error": str(e)}
    return results


def push_sprints(
    client: JiraClient,
    preview: dict[str, Any],
    issue_results: dict[str, Any],
    on_progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Create sprints and add issues to them. Needs a Scrum board in the project."""
    board_id = client.get_board_id()
    if board_id is None:
        return {
            "board_id": None,
            "sprints": [],
            "error": (
                "No Scrum board found for this project. Create one in Jira "
                "(Project settings → Boards) and retry, or skip sprint creation."
            ),
        }

    sprint_results = []
    for i, sprint in enumerate(preview["sprints"]):
        if on_progress:
            on_progress(f"Creating Sprints... {i+1} of {len(preview['sprints'])}: {sprint['name']}")
        try:
            sd = client.create_sprint(sprint["name"], sprint.get("goal") or "", board_id)
            sprint_id = sd.get("id")
            issue_keys = [
                (issue_results.get(tid) or {}).get("key")
                for tid in sprint["task_ids"]
            ]
            issue_keys = [k for k in issue_keys if k]
            if issue_keys:
                client.add_issues_to_sprint(sprint_id, issue_keys)
            sprint_results.append({
                "name": sprint["name"],
                "id": sprint_id,
                "issues_added": len(issue_keys),
                "error": None,
            })
        except JiraError as e:
            sprint_results.append({
                "name": sprint["name"],
                "id": None,
                "issues_added": 0,
                "error": str(e),
            })

    return {"board_id": board_id, "sprints": sprint_results, "error": None}
