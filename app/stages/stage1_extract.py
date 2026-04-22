"""Stage 1: Transcript parsing & requirement extraction.

Two operations:
  - extract(transcript): initial structured extraction with confidence per field
  - apply_correction(extraction, instruction): updates extraction in-place based
    on user's plain-language correction
"""
from __future__ import annotations

import json
from typing import Any

from app.llm import call_json


EXTRACT_SYSTEM = """You are a senior business analyst extracting structured requirements from client meeting transcripts.

Return ONLY a JSON object with this exact shape:

{
  "project_name":   {"value": "...", "confidence": "high|medium|low"},
  "client_name":    {"value": "...", "confidence": "high|medium|low"},
  "vendor_name":    {"value": "...", "confidence": "high|medium|low"},
  "modules": [
    {"name": "...", "description": "...", "priority": "High|Medium|Low",
     "deadline": "... or null", "confidence": "high|medium|low"}
  ],
  "requirements": [
    {"description": "...", "module": "...",
     "type": "Functional|Non-Functional|Integration", "confidence": "high|medium|low"}
  ],
  "integrations": [
    {"name": "...", "purpose": "...", "confidence": "high|medium|low"}
  ],
  "constraints": [
    {"description": "...", "category": "timeline|budget|compliance|technical|other",
     "confidence": "high|medium|low"}
  ],
  "assumptions": [
    {"description": "...", "confidence": "high|medium|low"}
  ],
  "unknowns": [
    {"description": "...", "owner": "... or null", "confidence": "high|medium|low"}
  ]
}

Rules:
- "confidence": "high" = explicitly stated; "medium" = strongly implied; "low" = inferred or unclear.
- Use "low" liberally — downstream reviewers need to see what you're guessing at.
- Every module name in requirements[] must match one in modules[].
- Unknowns are items mentioned but unresolved (e.g. "APIs to follow", "budget TBD").
- Assumptions are inferences you made that aren't in the transcript.
- If a field truly isn't in the transcript, use "Unknown" with confidence "low" — never invent.
"""


CORRECTION_SYSTEM = """You update a structured requirements extraction based on a user correction.

Input: the current extraction (JSON) and the user's correction in plain language.
Output: the FULL updated extraction JSON, same schema as input. Apply the correction precisely.
Do not invent other changes. Keep fields untouched unless the correction addresses them.
Return ONLY the JSON object.
"""


def extract(transcript: str) -> dict[str, Any]:
    user_msg = (
        "Extract requirements from the following meeting transcript. "
        "Return the JSON object described in the system message.\n\n"
        f"TRANSCRIPT:\n{transcript}"
    )
    return call_json(EXTRACT_SYSTEM, user_msg, temperature=0.1)


def apply_correction(extraction: dict[str, Any], instruction: str) -> dict[str, Any]:
    user_msg = (
        "CURRENT EXTRACTION:\n"
        f"{json.dumps(extraction, indent=2)}\n\n"
        "USER CORRECTION (plain language):\n"
        f"{instruction}\n\n"
        "Return the full updated extraction JSON."
    )
    return call_json(CORRECTION_SYSTEM, user_msg, temperature=0.1)
