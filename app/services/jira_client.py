"""Jira Cloud REST client.

Uses two APIs:
  - /rest/api/3/*        : issues, epics, projects
  - /rest/agile/1.0/*    : boards, sprints

Authentication: Basic auth with email + API token.
Get a token at https://id.atlassian.com/manage-api-tokens.

Exposed:
  - test_connection()
  - create_epic(summary, description)
  - create_issue(summary, description, issue_type, epic_key, priority)
  - get_board_id()
  - create_sprint(name, goal)
  - add_issues_to_sprint(sprint_id, issue_keys)
  - issue_url(key)
"""
from __future__ import annotations

import base64
import time
from typing import Any

import requests


MAX_RETRIES = 3


class JiraError(Exception):
    def __init__(self, message: str, status_code: int | None = None, body: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class JiraClient:
    def __init__(self, domain: str, email: str, api_token: str, project_key: str):
        self.domain = domain.rstrip("/").replace("https://", "").replace("http://", "")
        self.email = email
        self.api_token = api_token
        self.project_key = project_key
        token = base64.b64encode(f"{email}:{api_token}".encode()).decode()
        self.headers = {
            "Authorization": f"Basic {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    # ---------- low-level request with backoff ----------

    def _request(self, method: str, url: str, **kwargs) -> requests.Response:
        for attempt in range(MAX_RETRIES):
            resp = requests.request(method, url, headers=self.headers, timeout=30, **kwargs)
            if resp.status_code == 429:
                wait = int(resp.headers.get("Retry-After", "2"))
                time.sleep(wait)
                continue
            if 500 <= resp.status_code < 600 and attempt < MAX_RETRIES - 1:
                time.sleep(2 ** attempt)
                continue
            return resp
        return resp  # type: ignore[return-value]

    def _api3(self, path: str) -> str:
        return f"https://{self.domain}/rest/api/3{path}"

    def _agile(self, path: str) -> str:
        return f"https://{self.domain}/rest/agile/1.0{path}"

    # ---------- connection test ----------

    def test_connection(self) -> dict[str, Any]:
        resp = self._request("GET", self._api3(f"/project/{self.project_key}"))
        if resp.status_code == 200:
            data = resp.json()
            return {"ok": True, "project_name": data.get("name"), "project_key": data.get("key")}
        if resp.status_code == 401:
            raise JiraError("Authentication failed — check email and API token.", 401, resp.text)
        if resp.status_code == 404:
            raise JiraError(f"Project '{self.project_key}' not found on {self.domain}.", 404, resp.text)
        raise JiraError(f"Connection test failed: HTTP {resp.status_code}", resp.status_code, resp.text)

    # ---------- ADF (Atlassian Document Format) helper ----------

    @staticmethod
    def _to_adf(text: str) -> dict[str, Any]:
        """Wrap plain text into the minimal ADF structure Jira Cloud expects."""
        paragraphs = [p for p in text.split("\n\n") if p.strip()]
        if not paragraphs:
            paragraphs = [text or ""]
        return {
            "type": "doc",
            "version": 1,
            "content": [
                {
                    "type": "paragraph",
                    "content": [{"type": "text", "text": p}],
                }
                for p in paragraphs
            ],
        }

    # ---------- issue type discovery ----------

    def _issue_type_names(self) -> list[str]:
        resp = self._request("GET", self._api3(f"/project/{self.project_key}"))
        if resp.status_code != 200:
            return []
        data = resp.json()
        return [it.get("name", "") for it in data.get("issueTypes", [])]

    # ---------- create epic ----------

    def create_epic(self, summary: str, description: str) -> dict[str, Any]:
        """Create an Epic in Jira Cloud (next-gen projects: just an issue with type=Epic)."""
        payload = {
            "fields": {
                "project": {"key": self.project_key},
                "summary": summary[:250],
                "description": self._to_adf(description),
                "issuetype": {"name": "Epic"},
            }
        }
        resp = self._request("POST", self._api3("/issue"), json=payload)
        if resp.status_code not in (200, 201):
            raise JiraError(
                f"Failed to create Epic '{summary}': HTTP {resp.status_code} - {resp.text[:500]}",
                resp.status_code,
                resp.text,
            )
        return resp.json()

    # ---------- create issue (story/task) ----------

    def create_issue(
        self,
        summary: str,
        description: str,
        issue_type: str = "Task",
        epic_key: str | None = None,
        priority: str | None = None,
    ) -> dict[str, Any]:
        # Jira Cloud (next-gen) links child issues to an Epic via the "parent" field.
        fields: dict[str, Any] = {
            "project": {"key": self.project_key},
            "summary": summary[:250],
            "description": self._to_adf(description),
            "issuetype": {"name": issue_type},
        }
        if epic_key:
            fields["parent"] = {"key": epic_key}
        if priority:
            # Optional — will be silently ignored by some project configurations
            fields["priority"] = {"name": priority}

        payload = {"fields": fields}
        resp = self._request("POST", self._api3("/issue"), json=payload)
        if resp.status_code not in (200, 201):
            # Retry without priority if that's what's objected to
            if priority and "priority" in resp.text.lower():
                del fields["priority"]
                resp = self._request("POST", self._api3("/issue"), json={"fields": fields})
                if resp.status_code in (200, 201):
                    return resp.json()
            raise JiraError(
                f"Failed to create issue '{summary}': HTTP {resp.status_code} - {resp.text[:500]}",
                resp.status_code,
                resp.text,
            )
        return resp.json()

    # ---------- board & sprint ----------

    def get_board_id(self) -> int | None:
        """Find a Scrum board for this project. Returns the first one if multiple exist."""
        resp = self._request(
            "GET",
            self._agile("/board"),
            params={"projectKeyOrId": self.project_key, "type": "scrum"},
        )
        if resp.status_code != 200:
            return None
        boards = resp.json().get("values", [])
        return boards[0]["id"] if boards else None

    def create_sprint(self, name: str, goal: str, board_id: int) -> dict[str, Any]:
        payload = {"name": name[:30], "goal": goal[:250], "originBoardId": board_id}
        resp = self._request("POST", self._agile("/sprint"), json=payload)
        if resp.status_code not in (200, 201):
            raise JiraError(
                f"Failed to create sprint '{name}': HTTP {resp.status_code} - {resp.text[:500]}",
                resp.status_code,
                resp.text,
            )
        return resp.json()

    def add_issues_to_sprint(self, sprint_id: int, issue_keys: list[str]) -> None:
        if not issue_keys:
            return
        # Jira limits batches; chunk by 50
        for i in range(0, len(issue_keys), 50):
            chunk = issue_keys[i : i + 50]
            resp = self._request(
                "POST",
                self._agile(f"/sprint/{sprint_id}/issue"),
                json={"issues": chunk},
            )
            if resp.status_code not in (200, 204):
                raise JiraError(
                    f"Failed to add issues to sprint {sprint_id}: HTTP {resp.status_code} - {resp.text[:500]}",
                    resp.status_code,
                    resp.text,
                )

    def issue_url(self, key: str) -> str:
        return f"https://{self.domain}/browse/{key}"
