# Meeting Intelligence

A Streamlit app that takes a client meeting transcript and turns it into a Jira project. You upload the transcript, the app extracts requirements, asks you clarifying questions, drafts a scope of work, plans sprints, and pushes everything to Jira. You approve every step before it moves on.

## Setup

You need Python 3.10 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Copy the env file and add your API key:

```bash
cp .env.example .env
```

Open `.env` and put in a Groq API key.

Run the app:

```bash
streamlit run app.py
```

It opens in your browser at http://localhost:8501.

## How to use it

Create a project from the sidebar. The main area has five tabs, one per stage. Each stage has an approve button that unlocks the next one.

**Stage 1** — Paste or upload your transcript, click Extract. You'll see the requirements, modules, integrations, constraints, and unknowns the AI pulled out. Each field has a coloured dot for confidence (green/yellow/red). If something's wrong, describe the fix in plain English in the correction box and the AI will update it. When you're happy, tick the review box and approve.

**Stage 2** — Click Generate clarifying questions. The AI comes up with 5+ questions about things the transcript left unclear. Answer them, skip them with a reason, or mark them resolved. You can also ask your own questions and the AI answers using everything it knows about the project so far. When you're done, click approve.

**Stage 3** — Click Draft Scope of Work. You get a full SoW in markdown — executive summary, modules, integrations, out-of-scope items, the lot. Give it feedback in the text box and it'll revise with a changelog showing what changed. You need at least one feedback round before you can approve. The final SoW is downloadable as a .md file.

**Stage 4** — Click Generate tasks. The AI breaks the SoW into tasks with story points, dependencies, and acceptance criteria, then packs them into 2-week sprints with a 40-point cap. You can move tasks between sprints. The sprint names reflect their goal, not just "Sprint 1, Sprint 2".

**Stage 5** — Enter your Jira domain, email, API token, and project key. Click Test connection. Then you get a preview of every Epic, Issue, and Sprint that's about to be created. Confirm each batch separately (Epics first, then Issues, then Sprints). Live progress as it runs. If anything fails, you can retry just the failed items.

## Design decisions

**Streamlit.** Fast to build, everything in Python, good enough for a demo. Would pick FastAPI + React for production but that's overkill here.

**SQLite.** One row per project, JSON columns for each stage. Simple, no migrations.

**Groq.** Uses Llama 3.3 70B which is strong enough for everything here. The LLM layer is a thin wrapper in `app/llm.py` 

## Known limitations

- No login/auth. Intended for single-user local use.
- Needs a Scrum board for sprint creation. On Kanban projects, Epics and Issues still work but the Sprints batch shows a clear error.
- No undo for Jira writes. If you push and want to start over, delete the issues in Jira.
