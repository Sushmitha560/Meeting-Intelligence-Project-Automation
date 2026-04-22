"""Stage 2: Clarification loop.

  - generate_questions(transcript, extraction): 5+ targeted questions with rationale
  - generate_followup(question, answer, context): optional follow-up question or None
  - answer_user_question(question, context): AI answers user's own question
"""
from __future__ import annotations

import json
from typing import Any

from app.llm import call_json, call_text


QUESTIONS_SYSTEM = """You generate clarifying questions for a software project based on a meeting transcript and structured extraction.

Return ONLY a JSON object: {"questions": [...]}

Each question object has:
  {"id": "q1", "question": "...", "rationale": "...", "references": "..."}

Rules:
- Minimum 5 questions, maximum 10.
- Every question must target a real gap, unknown, ambiguity, or assumption — no generic filler.
- "rationale" explains WHY the question matters for scope/planning.
- "references" quotes or paraphrases the specific transcript line or extraction item that prompted the question.
- Prioritize questions whose answers would materially change the sprint plan or SoW.
- Cover: unresolved technical details (APIs, auth, endpoints), scope ambiguity (phase 1 vs phase 2),
  non-functional requirements (compliance, regions, performance), budget/timeline calibration,
  and integration specifics (protocols, data flow, who owns what).
"""


FOLLOWUP_SYSTEM = """You decide whether an answer to a clarification question opens a new, concrete follow-up question.

Return ONLY JSON: {"followup": "..." or null, "rationale": "..."}

Return a follow-up ONLY if the answer reveals a new, specific gap worth asking about.
If the answer resolves the question cleanly, return {"followup": null, "rationale": "resolved"}.
Be conservative — don't invent follow-ups for the sake of it.
"""


ANSWER_SYSTEM = """You are a senior solutions architect answering a user's question about the current project.

You have the transcript, extracted requirements, clarification Q&A so far, and (if available) the
current scope of work and sprint plan. Answer concisely and practically, grounded in what is known.
If something is unknown, say so and suggest what would resolve it. Plain prose, 2-5 sentences.
"""


def generate_questions(transcript: str, extraction: dict[str, Any]) -> list[dict[str, Any]]:
    user_msg = (
        "TRANSCRIPT:\n"
        f"{transcript}\n\n"
        "EXTRACTION:\n"
        f"{json.dumps(extraction, indent=2)}\n\n"
        "Generate the JSON list of clarification questions."
    )
    result = call_json(QUESTIONS_SYSTEM, user_msg, temperature=0.3)
    return result.get("questions", [])


def generate_followup(
    question: str, answer: str, transcript: str, extraction: dict[str, Any]
) -> str | None:
    user_msg = (
        f"ORIGINAL QUESTION: {question}\n\n"
        f"USER ANSWER: {answer}\n\n"
        "CONTEXT (transcript excerpt and extraction summary):\n"
        f"{transcript[:2000]}\n\n"
        f"Key unknowns: {json.dumps(extraction.get('unknowns', []))}\n\n"
        "Decide if a follow-up is warranted."
    )
    result = call_json(FOLLOWUP_SYSTEM, user_msg, temperature=0.2)
    fu = result.get("followup")
    return fu if isinstance(fu, str) and fu.strip() else None


def answer_user_question(
    question: str,
    transcript: str,
    extraction: dict[str, Any],
    qa_history: list[dict[str, Any]],
    sow: str | None = None,
    sprint_plan: dict[str, Any] | None = None,
) -> str:
    context_parts = [f"TRANSCRIPT:\n{transcript[:3000]}"]
    context_parts.append(f"EXTRACTION:\n{json.dumps(extraction, indent=2)[:3000]}")
    if qa_history:
        context_parts.append(f"CLARIFICATION Q&A SO FAR:\n{json.dumps(qa_history, indent=2)[:3000]}")
    if sow:
        context_parts.append(f"CURRENT SCOPE OF WORK:\n{sow[:3000]}")
    if sprint_plan:
        context_parts.append(f"CURRENT SPRINT PLAN:\n{json.dumps(sprint_plan, indent=2)[:3000]}")
    context_parts.append(f"USER QUESTION: {question}")
    return call_text(ANSWER_SYSTEM, "\n\n".join(context_parts), temperature=0.3)
