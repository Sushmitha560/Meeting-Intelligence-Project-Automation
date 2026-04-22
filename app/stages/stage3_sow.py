"""Stage 3: Scope of Work.

  - draft_sow(extraction, qa): initial SoW in markdown
  - revise_sow(current_sow, feedback, context): returns {sow, changelog}
"""
from __future__ import annotations

import json
from typing import Any

from app.llm import call_json, call_text


SOW_DRAFT_SYSTEM = """You are a senior consultant drafting a Scope of Work (SoW) for a software delivery engagement.

Write a complete SoW in well-structured Markdown with these sections (use these exact headings):

# Scope of Work
## 1. Executive Summary
## 2. In-Scope Items
(group by module)
## 3. Out-of-Scope Items
(explicit list — call out anything mentioned but excluded)
## 4. Modules & Deliverables
(for each module: features, deliverables, acceptance criteria)
## 5. Integrations
(for each: purpose, type/protocol, data flow direction, open questions)
## 6. Constraints & Assumptions
## 7. Open Items
(unresolved questions and dependencies on the client)
## 8. Timeline Overview
(based on any deadlines mentioned; 2-week sprints as the working unit)

Write in professional, concise prose. Use bullet lists where they aid scanability.
Base EVERY claim on the provided extraction and clarification Q&A — do not invent scope items.
When something is explicitly out of scope (e.g. a system mentioned but excluded), say so by name
in section 3.
"""


SOW_REVISE_SYSTEM = """You revise a Scope of Work document based on user feedback.

Return ONLY JSON: {"sow": "<full updated markdown>", "changelog": ["...", "..."]}

- "sow": the full revised SoW in markdown, same section structure.
- "changelog": a short bullet list of the concrete changes you made in this revision.
- Apply every feedback point the user raised. Don't silently refactor unrelated sections.
- If the user's feedback is ambiguous, apply the most reasonable interpretation and note it
  in the changelog.
"""


def draft_sow(extraction: dict[str, Any], qa: list[dict[str, Any]]) -> str:
    user_msg = (
        "EXTRACTION:\n"
        f"{json.dumps(extraction, indent=2)}\n\n"
        "CLARIFICATION Q&A:\n"
        f"{json.dumps(qa, indent=2)}\n\n"
        "Draft the full Scope of Work in markdown."
    )
    return call_text(SOW_DRAFT_SYSTEM, user_msg, temperature=0.3)


def revise_sow(
    current_sow: str,
    feedback: str,
    extraction: dict[str, Any],
    qa: list[dict[str, Any]],
) -> dict[str, Any]:
    user_msg = (
        f"CURRENT SOW:\n{current_sow}\n\n"
        f"USER FEEDBACK:\n{feedback}\n\n"
        "EXTRACTION (for reference):\n"
        f"{json.dumps(extraction, indent=2)[:3000]}\n\n"
        "CLARIFICATION Q&A (for reference):\n"
        f"{json.dumps(qa, indent=2)[:2000]}\n\n"
        "Return the JSON with updated sow and changelog."
    )
    return call_json(SOW_REVISE_SYSTEM, user_msg, temperature=0.2)
