"""Meeting Intelligence & Project Automation — Streamlit app.

Run: streamlit run app.py
"""
from __future__ import annotations

import os
from typing import Any

import streamlit as st
from dotenv import load_dotenv

from app import db
from app.stages import stage1_extract, stage2_clarify, stage3_sow, stage4_sprints, stage5_jira
from app.services.jira_client import JiraClient, JiraError

load_dotenv()
db.init_db()

st.set_page_config(page_title="Meeting Intelligence", layout="wide")

STAGE_NAMES = {
    1: "Transcript → Requirements",
    2: "Clarification Q&A",
    3: "Scope of Work",
    4: "Tasks & Sprints",
    5: "Push to Jira",
}


# ============================================================
# Sidebar: project switcher + stage progress
# ============================================================

def sidebar() -> int | None:
    st.sidebar.title("Meeting Intelligence")

    projects = db.list_projects()

    with st.sidebar.expander("➕ New Project", expanded=not projects):
        new_name = st.text_input("Project name", key="new_project_name")
        if st.button("Create", key="create_project_btn"):
            if not new_name.strip():
                st.warning("Please provide a name.")
            else:
                try:
                    pid = db.create_project(new_name.strip())
                    st.session_state["current_project_id"] = pid
                    st.rerun()
                except Exception as e:
                    st.error(f"Could not create project: {e}")

    if not projects:
        st.sidebar.info("Create a project to get started.")
        return None

    options = {p["id"]: p["name"] for p in projects}
    current_id = st.session_state.get("current_project_id") or projects[0]["id"]
    if current_id not in options:
        current_id = projects[0]["id"]

    selected = st.sidebar.selectbox(
        "Project",
        options=list(options.keys()),
        format_func=lambda pid: options[pid],
        index=list(options.keys()).index(current_id),
        key="project_selector",
    )
    if selected != st.session_state.get("current_project_id"):
        st.session_state["current_project_id"] = selected
        # Clear per-project UI state on switch
        for k in list(st.session_state.keys()):
            if k.startswith("stage_ui_"):
                del st.session_state[k]
        st.rerun()

    proj = db.get_project(selected)
    if proj is None:
        return None

    st.sidebar.markdown("---")
    st.sidebar.subheader("Progress")
    approved = set(proj["approved_stages"])
    current = proj["current_stage"]
    for s in range(1, 6):
        if s in approved:
            icon = "✅"
            label_suffix = " (approved)"
        elif s == current:
            icon = "🟡"
            label_suffix = " (active)"
        else:
            icon = "🔒"
            label_suffix = " (locked)"
        st.sidebar.write(f"{icon} **Stage {s}**: {STAGE_NAMES[s]}{label_suffix}")

    st.sidebar.markdown("---")
    with st.sidebar.expander("Danger zone"):
        if st.button("Delete this project", key="delete_project"):
            db.delete_project(selected)
            st.session_state.pop("current_project_id", None)
            st.rerun()

    return selected


# ============================================================
# Stage 1
# ============================================================

def _approved_banner(proj: dict[str, Any], stage: int) -> None:
    """Show a prominent 'click next tab' banner after a stage is approved.

    Streamlit can't auto-switch tabs, so after approval the user sees no
    obvious signal that the next stage is unlocked. This renders a persistent
    success banner inside the current tab pointing them to the next one.
    """
    if stage not in proj["approved_stages"]:
        return
    tab_labels = {1: "2 · Clarify", 2: "3 · SoW", 3: "4 · Sprints", 4: "5 · Jira", 5: None}
    next_label = tab_labels.get(stage)
    if next_label:
        st.success(
            f"**Stage {stage} approved.** "
            f"Click the **{next_label}** tab above to continue."
        )
    else:
        st.success(f"**Stage {stage} approved.** Pipeline complete — see the summary below.")


def render_stage1(proj: dict[str, Any]) -> None:
    pid = proj["id"]
    st.header("Stage 1 · Transcript → Requirements")
    _approved_banner(proj, 1)

    transcript = proj.get("transcript") or ""
    extraction = proj.get("stage1")

    col1, col2 = st.columns([1, 1])
    with col1:
        st.subheader("Transcript")
        uploaded = st.file_uploader("Upload a .txt transcript", type=["txt", "md"], key=f"upl_{pid}")
        if uploaded is not None:
            try:
                transcript = uploaded.read().decode("utf-8")
            except UnicodeDecodeError:
                st.error("Could not decode file — please upload UTF-8 text.")
        transcript = st.text_area(
            "Or paste transcript here",
            value=transcript,
            height=360,
            key=f"trans_{pid}",
        )
        if st.button("Save transcript", key=f"save_trans_{pid}"):
            db.save_transcript(pid, transcript)
            st.success("Saved.")
            st.rerun()

        can_extract = bool(transcript.strip())
        if st.button("Extract requirements", disabled=not can_extract, key=f"extract_{pid}"):
            db.save_transcript(pid, transcript)
            with st.spinner("Extracting structured requirements..."):
                try:
                    result = stage1_extract.extract(transcript)
                    db.save_stage(pid, 1, result)
                    st.rerun()
                except Exception as e:
                    st.error(f"Extraction failed: {e}")

    with col2:
        st.subheader("Extracted Requirements")
        if not extraction:
            st.info("No extraction yet. Upload or paste a transcript, then click Extract.")
        else:
            _render_extraction(extraction)

            st.markdown("---")
            st.markdown("#### 🛠 Correct the extraction")
            st.caption("Describe changes in plain language — the AI will update the extraction above.")
            instruction = st.text_area(
                "What should change?",
                key=f"correction_{pid}",
                placeholder="e.g. 'The vendor name is Orbit Labs, not Orbital Labs. Add a High priority module for audit logging.'",
                height=100,
            )
            cols = st.columns([1, 1, 2])
            if cols[0].button("Apply correction", disabled=not instruction.strip(), key=f"corr_btn_{pid}"):
                with st.spinner("Applying correction..."):
                    try:
                        updated = stage1_extract.apply_correction(extraction, instruction)
                        db.save_stage(pid, 1, updated)
                        # Clear the correction box by deleting its session-state key.
                        # (Assigning to a widget key AFTER the widget is rendered raises in Streamlit.)
                        st.session_state.pop(f"correction_{pid}", None)
                        st.rerun()
                    except Exception as e:
                        st.error(f"Correction failed: {e}")
            if cols[1].button("Re-extract from scratch", key=f"reextract_{pid}"):
                with st.spinner("Re-extracting..."):
                    try:
                        result = stage1_extract.extract(transcript)
                        db.save_stage(pid, 1, result)
                        st.rerun()
                    except Exception as e:
                        st.error(f"Extraction failed: {e}")

            st.markdown("---")
            reviewed = st.checkbox("I have reviewed the extraction", key=f"s1_reviewed_{pid}")
            if st.button("Approve Stage 1", disabled=not reviewed, key=f"approve_1_{pid}"):
                db.approve_stage(pid, 1)
                st.success("Stage 1 approved.")
                st.rerun()


def _confidence_badge(conf: str) -> str:
    return {"high": "🟢", "medium": "🟡", "low": "🔴"}.get(str(conf).lower(), "⚪")


def _render_extraction(extraction: dict[str, Any]) -> None:
    # Header fields
    for key in ("project_name", "client_name", "vendor_name"):
        item = extraction.get(key) or {}
        label = key.replace("_", " ").title()
        st.markdown(f"**{label}:** {item.get('value', '—')} {_confidence_badge(item.get('confidence', 'low'))}")

    st.markdown("#### Modules")
    modules = extraction.get("modules") or []
    if modules:
        for m in modules:
            st.markdown(
                f"- {_confidence_badge(m.get('confidence'))} **{m.get('name', 'Unknown')}** "
                f"_(priority: {m.get('priority', '?')}"
                + (f", deadline: {m['deadline']}" if m.get("deadline") else "")
                + f")_ — {m.get('description', '')}"
            )
    else:
        st.caption("_No modules identified._")

    with st.expander(f"Requirements ({len(extraction.get('requirements') or [])})", expanded=False):
        for r in extraction.get("requirements") or []:
            st.markdown(
                f"- {_confidence_badge(r.get('confidence'))} "
                f"**[{r.get('type', '?')}]** ({r.get('module', '?')}) {r.get('description', '')}"
            )

    with st.expander(f"Integrations ({len(extraction.get('integrations') or [])})", expanded=False):
        for it in extraction.get("integrations") or []:
            st.markdown(f"- {_confidence_badge(it.get('confidence'))} **{it.get('name')}** — {it.get('purpose', '')}")

    with st.expander(f"⛓ Constraints ({len(extraction.get('constraints') or [])})", expanded=False):
        for c in extraction.get("constraints") or []:
            st.markdown(f"- {_confidence_badge(c.get('confidence'))} _{c.get('category', 'other')}_ — {c.get('description', '')}")

    with st.expander(f"Assumptions ({len(extraction.get('assumptions') or [])})", expanded=False):
        for a in extraction.get("assumptions") or []:
            st.markdown(f"- {_confidence_badge(a.get('confidence'))} {a.get('description', '')}")

    with st.expander(f"Unknowns ({len(extraction.get('unknowns') or [])})", expanded=True):
        for u in extraction.get("unknowns") or []:
            owner = f" (owner: {u['owner']})" if u.get("owner") else ""
            st.markdown(f"- {_confidence_badge(u.get('confidence'))} {u.get('description', '')}{owner}")


# ============================================================
# Stage 2
# ============================================================

def render_stage2(proj: dict[str, Any]) -> None:
    pid = proj["id"]
    st.header("Stage 2 · Clarification Q&A")
    _approved_banner(proj, 2)

    if 1 not in proj["approved_stages"]:
        st.warning("Approve Stage 1 before running clarifications.")
        return

    state = proj.get("stage2") or {"questions": [], "user_questions": []}
    if "questions" not in state:
        state["questions"] = []
    if "user_questions" not in state:
        state["user_questions"] = []

    # Generate initial questions
    if not state["questions"]:
        if st.button("Generate clarifying questions", key=f"gen_q_{pid}"):
            with st.spinner("Thinking of targeted questions..."):
                try:
                    qs = stage2_clarify.generate_questions(proj["transcript"], proj["stage1"])
                    for i, q in enumerate(qs):
                        q.setdefault("id", f"q{i+1}")
                        q["answer"] = None
                        q["status"] = "open"  # open | answered | skipped | resolved
                        q["skip_reason"] = None
                    state["questions"] = qs
                    db.save_stage(pid, 2, state)
                    st.rerun()
                except Exception as e:
                    st.error(f"Could not generate questions: {e}")
        return

    st.subheader("AI-generated questions")
    for idx, q in enumerate(state["questions"]):
        status_icon = {
            "open": "⚪",
            "answered": "🟢",
            "skipped": "⏭",
            "resolved": "✅",
        }.get(q.get("status", "open"), "⚪")
        with st.container(border=True):
            st.markdown(f"{status_icon} **{q.get('question', '')}**")
            if q.get("rationale") or q.get("references"):
                st.caption(
                    (f"_Why:_ {q.get('rationale', '')}  " if q.get("rationale") else "")
                    + (f"  \n_Reference:_ {q.get('references', '')}" if q.get("references") else "")
                )

            if q.get("status") == "skipped":
                st.info(f"Skipped — {q.get('skip_reason') or 'no reason given'}")
            elif q.get("answer"):
                st.success(f"Answer: {q['answer']}")

            if q.get("status") in ("open", "answered"):
                ans_key = f"ans_{pid}_{q['id']}"
                answer = st.text_area(
                    "Your answer",
                    value=q.get("answer") or "",
                    key=ans_key,
                    height=80,
                )
                cols = st.columns([1, 1, 1, 4])
                if cols[0].button("Save answer", key=f"save_ans_{pid}_{q['id']}"):
                    q["answer"] = answer
                    q["status"] = "answered"
                    db.save_stage(pid, 2, state)
                    st.rerun()
                if cols[1].button("Generate follow-up", key=f"fu_{pid}_{q['id']}", disabled=not answer.strip()):
                    with st.spinner("Checking if this opens a follow-up..."):
                        try:
                            fu = stage2_clarify.generate_followup(
                                q["question"], answer, proj["transcript"], proj["stage1"]
                            )
                            q["answer"] = answer
                            if fu:
                                q["status"] = "answered"
                                state["questions"].append({
                                    "id": f"q_fu_{len(state['questions'])+1}",
                                    "question": fu,
                                    "rationale": f"Follow-up to: {q['question']}",
                                    "references": "Generated from your answer",
                                    "answer": None,
                                    "status": "open",
                                    "skip_reason": None,
                                })
                            else:
                                q["status"] = "resolved"
                            db.save_stage(pid, 2, state)
                            st.rerun()
                        except Exception as e:
                            st.error(f"Follow-up check failed: {e}")
                if cols[2].button("Mark resolved", key=f"res_{pid}_{q['id']}"):
                    q["answer"] = answer or q.get("answer")
                    q["status"] = "resolved"
                    db.save_stage(pid, 2, state)
                    st.rerun()

                with st.expander("⏭ Skip this question"):
                    reason = st.text_input("Reason (required)", key=f"skip_reason_{pid}_{q['id']}")
                    if st.button("Skip", key=f"skip_{pid}_{q['id']}", disabled=not reason.strip()):
                        q["status"] = "skipped"
                        q["skip_reason"] = reason
                        db.save_stage(pid, 2, state)
                        st.rerun()

    # User-initiated questions
    st.markdown("---")
    st.subheader("Your own questions")
    st.caption("Ask anything about the project, SoW, or sprint plan. The AI answers in context.")
    user_q = st.text_input("Your question", key=f"user_q_{pid}")
    if st.button("Ask", key=f"ask_{pid}", disabled=not user_q.strip()):
        with st.spinner("Thinking..."):
            try:
                sow = (proj.get("stage3") or {}).get("current_sow")
                sprint_plan = proj.get("stage4")
                ans = stage2_clarify.answer_user_question(
                    user_q, proj["transcript"], proj["stage1"], state["questions"],
                    sow=sow, sprint_plan=sprint_plan,
                )
                state["user_questions"].append({"question": user_q, "answer": ans})
                db.save_stage(pid, 2, state)
                st.rerun()
            except Exception as e:
                st.error(f"Could not answer: {e}")

    for entry in reversed(state.get("user_questions", [])):
        with st.container(border=True):
            st.markdown(f"**Q:** {entry['question']}")
            st.markdown(f"**A:** {entry['answer']}")

    st.markdown("---")
    resolved_count = sum(1 for q in state["questions"] if q.get("status") in ("resolved", "skipped", "answered"))
    st.caption(f"{resolved_count} of {len(state['questions'])} questions handled.")

    if st.button("Done with clarifications — approve Stage 2", key=f"approve_2_{pid}"):
        db.approve_stage(pid, 2)
        st.success("Stage 2 approved.")
        st.rerun()


# ============================================================
# Stage 3
# ============================================================

def render_stage3(proj: dict[str, Any]) -> None:
    pid = proj["id"]
    st.header("Stage 3 · Scope of Work")
    _approved_banner(proj, 3)

    if 2 not in proj["approved_stages"]:
        st.warning("Approve Stage 2 before drafting the SoW.")
        return

    state = proj.get("stage3") or {"current_sow": None, "revisions": [], "feedback_rounds": 0}

    if not state.get("current_sow"):
        if st.button("Draft Scope of Work", key=f"draft_{pid}"):
            with st.spinner("Drafting SoW from extraction and clarifications..."):
                try:
                    qa = [q for q in (proj.get("stage2") or {}).get("questions", []) if q.get("answer")]
                    sow = stage3_sow.draft_sow(proj["stage1"], qa)
                    state["current_sow"] = sow
                    state["revisions"] = [{"sow": sow, "changelog": ["Initial draft"]}]
                    state["feedback_rounds"] = 0
                    db.save_stage(pid, 3, state)
                    st.rerun()
                except Exception as e:
                    st.error(f"Draft failed: {e}")
        return

    st.subheader("Current draft")
    st.markdown(state["current_sow"])

    st.download_button(
        "⬇Download SoW (.md)",
        data=state["current_sow"],
        file_name=f"scope_of_work_{proj['name'].replace(' ', '_')}.md",
        mime="text/markdown",
        key=f"dl_{pid}",
    )

    st.markdown("---")
    st.subheader("Revise with feedback")
    feedback = st.text_area(
        "Free-text feedback",
        key=f"feedback_{pid}",
        height=140,
        placeholder="e.g. 'Add a section on data migration. Make it clear that Salesforce integration is out of scope. Shorten the executive summary.'",
    )
    if st.button("Apply feedback", disabled=not feedback.strip(), key=f"apply_fb_{pid}"):
        with st.spinner("Revising SoW..."):
            try:
                qa = [q for q in (proj.get("stage2") or {}).get("questions", []) if q.get("answer")]
                result = stage3_sow.revise_sow(state["current_sow"], feedback, proj["stage1"], qa)
                new_sow = result.get("sow", state["current_sow"])
                changelog = result.get("changelog", [])
                state["current_sow"] = new_sow
                state["revisions"].append({"sow": new_sow, "changelog": changelog, "feedback": feedback})
                state["feedback_rounds"] = state.get("feedback_rounds", 0) + 1
                db.save_stage(pid, 3, state)
                st.rerun()
            except Exception as e:
                st.error(f"Revision failed: {e}")

    if state.get("revisions") and len(state["revisions"]) > 1:
        with st.expander(f"Revision history ({len(state['revisions'])} versions)"):
            for i, rev in enumerate(state["revisions"]):
                st.markdown(f"**v{i+1}**")
                if rev.get("feedback"):
                    st.caption(f"Feedback: {rev['feedback']}")
                for c in rev.get("changelog", []):
                    st.markdown(f"- {c}")

    st.markdown("---")
    can_approve = state.get("feedback_rounds", 0) >= 1
    if not can_approve:
        st.caption("_At least one feedback round is required before approval._")
    if st.button("Approve final SoW", disabled=not can_approve, key=f"approve_3_{pid}"):
        db.approve_stage(pid, 3)
        st.success("Stage 3 approved.")
        st.rerun()


# ============================================================
# Stage 4
# ============================================================

def render_stage4(proj: dict[str, Any]) -> None:
    pid = proj["id"]
    st.header("Stage 4 · Tasks & Sprint Plan")
    _approved_banner(proj, 4)

    if 3 not in proj["approved_stages"]:
        st.warning("Approve Stage 3 before generating tasks.")
        return

    state = proj.get("stage4") or {"tasks": [], "sprints": [], "sprint_meta": [], "warnings": []}

    if not state.get("tasks"):
        if st.button("⚙️ Generate tasks & sprint plan", key=f"gen_tasks_{pid}"):
            sow = (proj.get("stage3") or {}).get("current_sow", "")
            qa = [q for q in (proj.get("stage2") or {}).get("questions", []) if q.get("answer")]
            with st.spinner("Breaking the SoW into tasks..."):
                try:
                    tasks = stage4_sprints.generate_tasks(sow, proj["stage1"], qa)
                except Exception as e:
                    st.error(f"Task generation failed: {e}")
                    return
            with st.spinner("Packing into sprints..."):
                pack = stage4_sprints.pack_sprints(tasks)
                sprint_meta = stage4_sprints.name_sprints(pack["sprints"], tasks)
                state = {
                    "tasks": tasks,
                    "sprints": pack["sprints"],
                    "warnings": pack["warnings"],
                    "sprint_meta": sprint_meta,
                }
                db.save_stage(pid, 4, state)
                st.rerun()
        return

    tasks = state["tasks"]
    sprints = state["sprints"]
    sprint_meta = state.get("sprint_meta", [])
    by_id = {t["id"]: t for t in tasks}

    if state.get("warnings"):
        for w in state["warnings"]:
            st.warning(w)

    # Sprint table
    st.subheader("Sprint plan")
    rows = []
    for i, s in enumerate(sprints):
        meta = next((m for m in sprint_meta if m.get("index") == i), {})
        pts = sum(by_id[tid]["story_points"] for tid in s)
        rows.append({
            "Sprint": meta.get("name", f"Sprint {i+1}"),
            "Goal": meta.get("goal", ""),
            "Tasks": len(s),
            "Story points": pts,
            "Over cap?": "yes" if pts > 40 else "",
        })
    st.dataframe(rows, use_container_width=True, hide_index=True)

    # Per-sprint detail with move controls
    st.subheader("Tasks by sprint")
    for i, s in enumerate(sprints):
        meta = next((m for m in sprint_meta if m.get("index") == i), {})
        name = meta.get("name", f"Sprint {i+1}")
        pts = sum(by_id[tid]["story_points"] for tid in s)
        with st.expander(f"**{name}** · {len(s)} tasks · {pts} pts", expanded=(i < 2)):
            if meta.get("goal"):
                st.caption(f"Goal: {meta['goal']}")
            for tid in s:
                t = by_id[tid]
                cols = st.columns([3, 1, 1, 1, 1])
                cols[0].markdown(
                    f"**{t['title']}** · _{t['module']}_ · {t.get('type','Task')}"
                )
                cols[0].caption(t.get("description", ""))
                cols[1].markdown(f"{t.get('priority', '?')}")
                cols[2].markdown(f"{t.get('story_points')} pts")
                move_options = [j for j in range(len(sprints)) if j != i]
                target = cols[3].selectbox(
                    "Move to",
                    options=[""] + [f"Sprint {j+1}" for j in move_options],
                    key=f"move_{pid}_{tid}",
                    label_visibility="collapsed",
                )
                if cols[4].button("Move", key=f"mv_btn_{pid}_{tid}", disabled=not target):
                    target_idx = int(target.split(" ")[1]) - 1
                    # Perform move
                    sprints[i].remove(tid)
                    sprints[target_idx].append(tid)
                    state["sprints"] = sprints
                    # Re-validate
                    issues = stage4_sprints.validate_plan(tasks, sprints)
                    state["warnings"] = issues
                    db.save_stage(pid, 4, state)
                    st.rerun()
                if t.get("dependencies"):
                    dep_titles = [by_id[d]["title"] for d in t["dependencies"] if d in by_id]
                    st.caption(f"↳ depends on: {'; '.join(dep_titles)}")
                if t.get("acceptance_criteria"):
                    with st.container():
                        for ac in t["acceptance_criteria"]:
                            st.markdown(f"  ✓ {ac}")
                st.divider()

    col_a, col_b = st.columns(2)
    if col_a.button("Re-pack sprints from scratch", key=f"repack_{pid}"):
        pack = stage4_sprints.pack_sprints(tasks)
        sprint_meta = stage4_sprints.name_sprints(pack["sprints"], tasks)
        state.update({
            "sprints": pack["sprints"],
            "warnings": pack["warnings"],
            "sprint_meta": sprint_meta,
        })
        db.save_stage(pid, 4, state)
        st.rerun()

    st.markdown("---")
    if st.button("Approve sprint plan", key=f"approve_4_{pid}"):
        db.approve_stage(pid, 4)
        st.success("Stage 4 approved.")
        st.rerun()


# ============================================================
# Stage 5
# ============================================================

def render_stage5(proj: dict[str, Any]) -> None:
    pid = proj["id"]
    st.header("Stage 5 · Push to Jira")
    _approved_banner(proj, 5)

    if 4 not in proj["approved_stages"]:
        st.warning("Approve Stage 4 before pushing to Jira.")
        return

    cfg = proj.get("jira_config") or {
        "domain": os.environ.get("JIRA_DOMAIN", ""),
        "email": os.environ.get("JIRA_EMAIL", ""),
        "token": os.environ.get("JIRA_API_TOKEN", ""),
        "project_key": os.environ.get("JIRA_PROJECT_KEY", ""),
    }

    with st.expander("Jira connection", expanded=not _creds_filled(cfg)):
        st.caption(
            "Generate an API token at https://id.atlassian.com/manage-api-tokens. "
            "Your Jira domain looks like `your-name.atlassian.net`."
        )
        cfg["domain"] = st.text_input("Jira domain", value=cfg.get("domain", ""), key=f"jd_{pid}", placeholder="your-name.atlassian.net")
        cfg["email"] = st.text_input("Email", value=cfg.get("email", ""), key=f"je_{pid}")
        cfg["token"] = st.text_input("API token", value=cfg.get("token", ""), type="password", key=f"jt_{pid}")
        cfg["project_key"] = st.text_input("Project key", value=cfg.get("project_key", ""), key=f"jk_{pid}", placeholder="e.g. KAN")
        cols = st.columns([1, 1, 2])
        if cols[0].button("Save credentials", key=f"save_jira_{pid}"):
            db.save_jira_config(pid, cfg)
            st.success("Saved.")
            st.rerun()
        if cols[1].button("🔌 Test connection", disabled=not _creds_filled(cfg), key=f"test_jira_{pid}"):
            db.save_jira_config(pid, cfg)
            try:
                client = JiraClient(cfg["domain"], cfg["email"], cfg["token"], cfg["project_key"])
                result = client.test_connection()
                st.success(f"Connected to '{result['project_name']}' ({result['project_key']}).")
            except JiraError as e:
                st.error(f"Connection failed: {e}")
            except Exception as e:
                st.error(f"Error: {e}")

    if not _creds_filled(cfg):
        return

    # Build preview
    s4 = proj["stage4"]
    preview = stage5_jira.build_preview(s4["tasks"], s4["sprints"], s4.get("sprint_meta", []))

    state = proj.get("stage5") or {
        "preview": preview,
        "epic_results": {},
        "issue_results": {},
        "sprint_results": None,
    }

    st.subheader("Preview")
    tab_e, tab_i, tab_s = st.tabs([
        f"Epics ({len(preview['epics'])})",
        f"Issues ({len(preview['issues'])})",
        f"Sprints ({len(preview['sprints'])})",
    ])
    with tab_e:
        for e in preview["epics"]:
            status = state["epic_results"].get(e["module"]) or {}
            badge = "✅ " + status["key"] if status.get("key") else ("❌" if status.get("error") else "⏳")
            st.markdown(f"{badge} **{e['summary']}**")
            if status.get("error"):
                st.error(status["error"])
    with tab_i:
        for it in preview["issues"]:
            status = state["issue_results"].get(it["task_id"]) or {}
            badge = "✅ " + status["key"] if status.get("key") else ("❌" if status.get("error") else "⏳")
            st.markdown(f"{badge} [{it['issue_type']}] {it['summary']}  ·  _{it['module']}_  ·  {it['story_points']} pts")
            if status.get("error"):
                st.error(status["error"])
    with tab_s:
        for sp in preview["sprints"]:
            st.markdown(f"**{sp['name']}** — {sp['task_count']} tasks, {sp['total_points']} pts")
            if sp.get("goal"):
                st.caption(sp["goal"])
        if state.get("sprint_results"):
            sr = state["sprint_results"]
            if sr.get("error"):
                st.error(sr["error"])
            for s in sr.get("sprints", []):
                badge = "✅" if s.get("id") and not s.get("error") else "❌"
                st.markdown(f"{badge} {s['name']} — {s.get('issues_added', 0)} issues")
                if s.get("error"):
                    st.caption(s["error"])

    st.markdown("---")
    st.subheader("Push batches")
    st.caption("Confirm each batch separately. Every write is explicit.")

    epics_done = bool(state["epic_results"]) and all(v.get("key") for v in state["epic_results"].values())
    issues_done = bool(state["issue_results"]) and all(v.get("key") for v in state["issue_results"].values())
    sprints_done = bool(state.get("sprint_results") and not state["sprint_results"].get("error"))

    progress_box = st.empty()

    # Batch 1: Epics
    cols = st.columns(3)
    confirm_epics = cols[0].checkbox(f"Confirm: create {len(preview['epics'])} Epics", key=f"ce_{pid}")
    if cols[0].button("Push Epics", disabled=not confirm_epics or epics_done, key=f"push_e_{pid}"):
        client = JiraClient(cfg["domain"], cfg["email"], cfg["token"], cfg["project_key"])
        try:
            results = stage5_jira.push_epics(client, preview, on_progress=lambda m: progress_box.info(m))
            state["epic_results"] = results
            db.save_stage(pid, 5, state)
            progress_box.success("Epics batch complete.")
            st.rerun()
        except Exception as e:
            st.error(f"Epic batch failed: {e}")

    # Batch 2: Issues (requires epics done)
    confirm_issues = cols[1].checkbox(f"Confirm: create {len(preview['issues'])} Issues", key=f"ci_{pid}", disabled=not epics_done)
    if cols[1].button("Push Issues", disabled=not confirm_issues or issues_done or not epics_done, key=f"push_i_{pid}"):
        client = JiraClient(cfg["domain"], cfg["email"], cfg["token"], cfg["project_key"])
        try:
            results = stage5_jira.push_issues(
                client, preview, state["epic_results"],
                on_progress=lambda m: progress_box.info(m),
            )
            state["issue_results"] = results
            db.save_stage(pid, 5, state)
            progress_box.success("Issues batch complete.")
            st.rerun()
        except Exception as e:
            st.error(f"Issue batch failed: {e}")

    # Batch 3: Sprints (requires issues done)
    confirm_sprints = cols[2].checkbox(f"Confirm: create {len(preview['sprints'])} Sprints", key=f"cs_{pid}", disabled=not issues_done)
    if cols[2].button("Push Sprints", disabled=not confirm_sprints or sprints_done or not issues_done, key=f"push_s_{pid}"):
        client = JiraClient(cfg["domain"], cfg["email"], cfg["token"], cfg["project_key"])
        try:
            results = stage5_jira.push_sprints(
                client, preview, state["issue_results"],
                on_progress=lambda m: progress_box.info(m),
            )
            state["sprint_results"] = results
            db.save_stage(pid, 5, state)
            progress_box.success("Sprints batch complete.")
            st.rerun()
        except Exception as e:
            st.error(f"Sprint batch failed: {e}")

    # Partial-failure retries
    failed_epics = [m for m, v in state["epic_results"].items() if v.get("error")]
    failed_issues = [tid for tid, v in state["issue_results"].items() if v.get("error")]
    if failed_epics or failed_issues:
        st.markdown("---")
        st.subheader("Partial failures")
        if failed_epics:
            st.write(f"Failed Epics: {', '.join(failed_epics)}")
            if st.button("Retry failed Epics", key=f"retry_e_{pid}"):
                client = JiraClient(cfg["domain"], cfg["email"], cfg["token"], cfg["project_key"])
                retry_preview = {"epics": [e for e in preview["epics"] if e["module"] in failed_epics]}
                results = stage5_jira.push_epics(client, retry_preview, on_progress=lambda m: progress_box.info(m))
                state["epic_results"].update(results)
                db.save_stage(pid, 5, state)
                st.rerun()
        if failed_issues:
            st.write(f"Failed Issues: {len(failed_issues)}")
            if st.button("Retry failed Issues", key=f"retry_i_{pid}"):
                client = JiraClient(cfg["domain"], cfg["email"], cfg["token"], cfg["project_key"])
                retry_preview = {"issues": [it for it in preview["issues"] if it["task_id"] in failed_issues]}
                results = stage5_jira.push_issues(client, retry_preview, state["epic_results"],
                                                  on_progress=lambda m: progress_box.info(m))
                state["issue_results"].update(results)
                db.save_stage(pid, 5, state)
                st.rerun()

    # Summary
    if epics_done and issues_done:
        st.markdown("---")
        st.subheader("Summary")
        summary_rows = []
        for tid, r in state["issue_results"].items():
            t = next((t for t in s4["tasks"] if t["id"] == tid), None)
            if t and r.get("key"):
                summary_rows.append({
                    "Task": t["title"],
                    "Module": t["module"],
                    "Jira Key": r["key"],
                    "Link": r["url"],
                })
        st.dataframe(summary_rows, use_container_width=True, hide_index=True,
                     column_config={"Link": st.column_config.LinkColumn("Link")})
        if sprints_done:
            st.success("All batches complete. Full pipeline delivered to Jira.")
            db.approve_stage(pid, 5)


def _creds_filled(cfg: dict[str, Any]) -> bool:
    return all(cfg.get(k) for k in ("domain", "email", "token", "project_key"))


# ============================================================
# Main
# ============================================================

def main() -> None:
    pid = sidebar()
    if pid is None:
        st.title("Meeting Intelligence & Project Automation")
        st.markdown(
            "Create a project in the sidebar to get started.\n\n"
            "This app turns client meeting transcripts into structured requirements, "
            "a reviewed Scope of Work, a sprint plan, and Jira tickets — with explicit "
            "human approval at every stage."
        )
        return

    proj = db.get_project(pid)
    if not proj:
        st.error("Project not found.")
        return

    st.title(f"{proj['name']}")

    tabs = st.tabs([f"1 · Extract", f"2 · Clarify", f"3 · SoW", f"4 · Sprints", f"5 · Jira"])

    with tabs[0]:
        render_stage1(proj)
    with tabs[1]:
        render_stage2(proj)
    with tabs[2]:
        render_stage3(proj)
    with tabs[3]:
        render_stage4(proj)
    with tabs[4]:
        render_stage5(proj)


if __name__ == "__main__":
    main()
