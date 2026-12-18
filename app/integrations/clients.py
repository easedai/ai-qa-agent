"""Integration clients: Jira, Azure DevOps, Slack, Figma,
TestRail, Zephyr Scale and Xray (test-management push).

Each client:
- is only constructed when its feature toggle is enabled (enforced by the
  API layer in ``app.main``),
- reads credentials from saved integration settings or environment
  variables (``app.integration_settings.get_setting``), never from requests,
- reports which environment variables are missing by *name* (never values),
- accepts an ``httpx`` transport so it can be unit-tested without network.

The import clients normalise external work items into the shape the QA
agent already understands: ``{source, id, feature, requirement,
acceptance_criteria, url}``.
"""

from __future__ import annotations

import base64
import re

import httpx

from ..integration_settings import get_setting


class IntegrationNotConfigured(RuntimeError):
    def __init__(self, integration: str, missing: list[str]):
        self.integration = integration
        self.missing = missing
        super().__init__(
            f"{integration} is enabled but not configured. "
            f"Set: {', '.join(missing)}"
        )


def _missing(*names: str) -> list[str]:
    return [name for name in names if not get_setting(name)]


def _strip_html(text: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", text or "", flags=re.I)
    text = re.sub(r"</(p|li|div)>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _adf_to_text(node) -> str:
    """Flatten Atlassian Document Format (Jira descriptions) to plain text."""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "".join(_adf_to_text(item) for item in node)
    if isinstance(node, dict):
        text = node.get("text", "")
        children = "".join(_adf_to_text(child) for child in node.get("content", []))
        suffix = "\n" if node.get("type") in ("paragraph", "listItem", "heading") else ""
        return text + children + suffix
    return ""


def _extract_acceptance_criteria(text: str, fields: dict) -> str:
    """Acceptance criteria from a configured custom field or the
    description's Acceptance Criteria section (common Jira layouts)."""
    custom_field = get_setting("JIRA_ACCEPTANCE_CRITERIA_FIELD").strip()
    candidates = []
    if custom_field:
        candidates.append(fields.get(custom_field))
    # Common AC custom fields are often plain/ADF text; only trust a
    # field whose name cannot be known here when explicitly configured.
    for value in candidates:
        extracted = _adf_to_text(value or "").strip() if not isinstance(value, str) else value.strip()
        if extracted:
            return extracted
    match = re.search(
        r"acceptance criteria\s*:?\s*\n(.*?)(?:\n\s*\n[A-Z][^\n]{0,60}:\s*\n|\Z)",
        text or "", flags=re.I | re.S)
    return match.group(1).strip() if match else ""


class JiraClient:
    """Import a Jira issue as a requirement. Toggle: FEATURE_JIRA."""

    required_env = ("JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN")

    def __init__(self, transport: httpx.BaseTransport | None = None):
        missing = _missing(*self.required_env)
        if missing:
            raise IntegrationNotConfigured("Jira", missing)
        self.base_url = get_setting("JIRA_BASE_URL").rstrip("/")
        auth = base64.b64encode(
            f"{get_setting('JIRA_EMAIL')}:{get_setting('JIRA_API_TOKEN')}".encode()
        ).decode()
        self._client = httpx.Client(
            transport=transport, timeout=30,
            headers={"Authorization": f"Basic {auth}", "Accept": "application/json"},
        )

    @classmethod
    def configured(cls) -> bool:
        return not _missing(*cls.required_env)

    def import_issue(self, issue_key: str) -> dict:
        response = self._client.get(f"{self.base_url}/rest/api/3/issue/{issue_key}")
        response.raise_for_status()
        fields = response.json().get("fields", {})
        description = _adf_to_text(fields.get("description") or "").strip()
        criteria = _extract_acceptance_criteria(description, fields)
        return {
            "source": "jira",
            "type": "jira",
            "id": issue_key,
            "feature": fields.get("summary", issue_key),
            "title": fields.get("summary", issue_key),
            "requirement": description or fields.get("summary", ""),
            "acceptance_criteria": criteria,
            "context": "",
            "frames": [],
            "texts": [],
            "url": f"{self.base_url}/browse/{issue_key}",
        }


class AzureDevOpsClient:
    """Import an Azure DevOps work item. Toggle: FEATURE_AZURE_DEVOPS."""

    required_env = ("AZURE_DEVOPS_ORG", "AZURE_DEVOPS_PROJECT", "AZURE_DEVOPS_PAT")

    def __init__(self, transport: httpx.BaseTransport | None = None):
        missing = _missing(*self.required_env)
        if missing:
            raise IntegrationNotConfigured("Azure DevOps", missing)
        self.org = get_setting("AZURE_DEVOPS_ORG")
        self.project = get_setting("AZURE_DEVOPS_PROJECT")
        auth = base64.b64encode(f":{get_setting('AZURE_DEVOPS_PAT')}".encode()).decode()
        self._client = httpx.Client(
            transport=transport, timeout=30,
            headers={"Authorization": f"Basic {auth}", "Accept": "application/json"},
        )

    @classmethod
    def configured(cls) -> bool:
        return not _missing(*cls.required_env)

    def import_work_item(self, work_item_id: int) -> dict:
        url = (f"https://dev.azure.com/{self.org}/{self.project}"
               f"/_apis/wit/workitems/{work_item_id}?api-version=7.1")
        response = self._client.get(url)
        response.raise_for_status()
        fields = response.json().get("fields", {})
        return {
            "source": "azure_devops",
            "type": "azure_devops",
            "id": str(work_item_id),
            "feature": fields.get("System.Title", f"Work item {work_item_id}"),
            "title": fields.get("System.Title", f"Work item {work_item_id}"),
            "requirement": _strip_html(fields.get("System.Description", "")),
            "acceptance_criteria": _strip_html(
                fields.get("Microsoft.VSTS.Common.AcceptanceCriteria", "")),
            "context": "",
            "frames": [],
            "texts": [],
            "url": (f"https://dev.azure.com/{self.org}/{self.project}"
                    f"/_workitems/edit/{work_item_id}"),
        }


class SlackClient:
    """Send a message to Slack. Toggle: FEATURE_SLACK.

    Uses an incoming webhook when ``SLACK_WEBHOOK_URL`` is set, otherwise
    the Web API with ``SLACK_BOT_TOKEN`` + ``SLACK_CHANNEL``.
    """

    def __init__(self, transport: httpx.BaseTransport | None = None):
        self.webhook_url = get_setting("SLACK_WEBHOOK_URL")
        self.bot_token = get_setting("SLACK_BOT_TOKEN")
        self.channel = get_setting("SLACK_CHANNEL")
        if not self.webhook_url and not (self.bot_token and self.channel):
            raise IntegrationNotConfigured(
                "Slack", ["SLACK_WEBHOOK_URL (or SLACK_BOT_TOKEN + SLACK_CHANNEL)"])
        self._client = httpx.Client(transport=transport, timeout=30)

    @classmethod
    def configured(cls) -> bool:
        return bool(get_setting("SLACK_WEBHOOK_URL")
                    or (get_setting("SLACK_BOT_TOKEN") and get_setting("SLACK_CHANNEL")))

    def notify(self, message: str) -> dict:
        if self.webhook_url:
            response = self._client.post(self.webhook_url, json={"text": message})
            response.raise_for_status()
            return {"sent": True, "via": "webhook"}
        response = self._client.post(
            "https://slack.com/api/chat.postMessage",
            headers={"Authorization": f"Bearer {self.bot_token}"},
            json={"channel": self.channel, "text": message},
        )
        response.raise_for_status()
        payload = response.json()
        if not payload.get("ok"):
            raise RuntimeError(f"Slack API error: {payload.get('error', 'unknown')}")
        return {"sent": True, "via": "chat.postMessage", "channel": self.channel}


class FigmaClient:
    """Read Figma file structure for UI test design. Toggle: FEATURE_FIGMA."""

    required_env = ("FIGMA_ACCESS_TOKEN",)

    def __init__(self, transport: httpx.BaseTransport | None = None):
        missing = _missing(*self.required_env)
        if missing:
            raise IntegrationNotConfigured("Figma", missing)
        self._client = httpx.Client(
            transport=transport, timeout=30,
            headers={"X-Figma-Token": get_setting("FIGMA_ACCESS_TOKEN")},
        )

    @classmethod
    def configured(cls) -> bool:
        return not _missing(*cls.required_env)

    def file_summary(self, file_key: str) -> dict:
        response = self._client.get(f"https://api.figma.com/v1/files/{file_key}")
        response.raise_for_status()
        data = response.json()
        document = data.get("document", {})
        pages = [child.get("name", "") for child in document.get("children", [])]
        frames: list[str] = []
        for page in document.get("children", []):
            for child in page.get("children", []):
                if child.get("type") in ("FRAME", "COMPONENT"):
                    frames.append(child.get("name", ""))
        texts: list[str] = []

        def collect_text(node) -> None:
            if len(texts) >= 100 or not isinstance(node, dict):
                return
            if node.get("type") == "TEXT":
                value = str(node.get("characters", "")).strip()
                if value and value not in texts:
                    texts.append(value[:200])
            for child in node.get("children", []) or []:
                collect_text(child)

        collect_text(document)
        name = data.get("name", "")
        return {
            "source": "figma",
            "type": "figma",
            "id": file_key,
            "name": name,
            "title": name,
            "feature": name,
            "requirement": (
                f"Figma design '{name}' with frames: "
                + ", ".join(frames[:50])) if frames else f"Figma design '{name}'.",
            "acceptance_criteria": "",
            "context": "Design text (labels/buttons/errors): "
                       + " | ".join(texts) if texts else "",
            "last_modified": data.get("lastModified", ""),
            "pages": pages,
            "frames": frames[:50],
            "texts": texts,
            "url": f"https://www.figma.com/file/{file_key}",
            "ui_test_hint": (
                "Generate UI cases for each frame: layout, empty/error states, "
                "responsive behaviour and accessibility labels."
            ),
        }




# ---------------------------------------------------------------------------
# Test-management push: TestRail / Zephyr Scale / Xray
#
# Each pushes generated/approved cases into the tool's own API shape.
# Verified against mocked HTTP transports only - never claim live
# verification without the user's own account credentials.
# ---------------------------------------------------------------------------

_PRIORITY_IDS = {"critical": 4, "high": 3, "medium": 2, "low": 1}


def _steps_text(case: dict) -> str:
    steps = case.get("steps") or []
    if isinstance(steps, str):
        steps = [steps]
    return "\n".join(f"{i}. {step}" for i, step in enumerate(steps, start=1))


def _execution_text(case: dict) -> str:
    """Execution result for test-management push (where sensible)."""
    parts = []
    status = str(case.get("execution_status") or "not_run")
    if status != "not_run":
        parts.append(f"Execution status: {status}")
    if case.get("actual_result"):
        parts.append(f"Actual result: {case['actual_result']}")
    if case.get("bug_id"):
        parts.append(f"Bug ID: {case['bug_id']}")
    if case.get("executed_by"):
        parts.append(f"Executed by: {case['executed_by']}")
    if case.get("executed_at"):
        parts.append(f"Executed at: {case['executed_at']}")
    return "\n".join(parts)


def _with_execution(text: str, case: dict) -> str:
    execution = _execution_text(case)
    return text + (f"\n\n{execution}" if execution else "")


def _refs_text(case: dict) -> str:
    refs = list(case.get("tags") or []) + list(case.get("sources") or [])
    if case.get("bug_id"):
        refs.append(str(case["bug_id"]))
    return ", ".join(dict.fromkeys(refs))


def _preconditions_text(case: dict) -> str:
    preconditions = case.get("preconditions") or []
    if isinstance(preconditions, str):
        return preconditions
    return "\n".join(str(item) for item in preconditions)


class TestRailClient:
    """Push cases to TestRail (add_case). Toggle: FEATURE_TESTRAIL."""

    required_env = ("TESTRAIL_BASE_URL", "TESTRAIL_EMAIL",
                    "TESTRAIL_API_KEY", "TESTRAIL_PROJECT_ID")

    def __init__(self, transport: httpx.BaseTransport | None = None):
        missing = _missing(*self.required_env)
        if missing:
            raise IntegrationNotConfigured("TestRail", missing)
        self.base_url = get_setting("TESTRAIL_BASE_URL").rstrip("/")
        self.project_id = get_setting("TESTRAIL_PROJECT_ID")
        self.section_id = get_setting("TESTRAIL_SECTION_ID")
        auth = base64.b64encode(
            f"{get_setting('TESTRAIL_EMAIL')}:{get_setting('TESTRAIL_API_KEY')}".encode()
        ).decode()
        self._client = httpx.Client(
            transport=transport, timeout=30, trust_env=False,
            headers={"Authorization": f"Basic {auth}",
                     "Content-Type": "application/json"},
        )

    @classmethod
    def configured(cls) -> bool:
        return not _missing(*cls.required_env)

    def _section(self) -> str:
        if self.section_id:
            return self.section_id
        response = self._client.get(
            f"{self.base_url}/index.php?/api/v2/get_sections/{self.project_id}")
        response.raise_for_status()
        sections = response.json().get("sections") or []
        if not sections:
            raise RuntimeError("TestRail project has no sections; "
                               "set TESTRAIL_SECTION_ID.")
        return str(sections[0]["id"])

    def push_cases(self, test_cases: list[dict]) -> dict:
        section_id = self._section()
        pushed = []
        for case in test_cases:
            response = self._client.post(
                f"{self.base_url}/index.php?/api/v2/add_case/{section_id}",
                json={
                    "title": case.get("title", "Untitled case"),
                    "priority_id": _PRIORITY_IDS.get(
                        str(case.get("priority", "medium")).lower(), 2),
                    "custom_preconds": _preconditions_text(case),
                    "custom_steps": _with_execution(_steps_text(case), case),
                    "custom_expected": case.get("expected_result", ""),
                    "refs": _refs_text(case),
                },
            )
            response.raise_for_status()
            data = response.json()
            pushed.append({"case_id": case.get("id"),
                           "external_id": data.get("id"),
                           "title": case.get("title", "")})
        return {"integration": "testrail", "pushed": len(pushed), "cases": pushed}


class ZephyrClient:
    """Push cases to Zephyr Scale (Jira app). Toggle: FEATURE_ZEPHYR."""

    required_env = ("ZEPHYR_BASE_URL", "ZEPHYR_API_TOKEN", "ZEPHYR_PROJECT_KEY")

    def __init__(self, transport: httpx.BaseTransport | None = None):
        missing = _missing(*self.required_env)
        if missing:
            raise IntegrationNotConfigured("Zephyr Scale", missing)
        self.base_url = get_setting("ZEPHYR_BASE_URL").rstrip("/")
        self.project_key = get_setting("ZEPHYR_PROJECT_KEY")
        self._client = httpx.Client(
            transport=transport, timeout=30, trust_env=False,
            headers={"Authorization": f"Bearer {get_setting('ZEPHYR_API_TOKEN')}",
                     "Content-Type": "application/json"},
        )

    @classmethod
    def configured(cls) -> bool:
        return not _missing(*cls.required_env)

    def push_cases(self, test_cases: list[dict]) -> dict:
        pushed = []
        for case in test_cases:
            steps = case.get("steps") or []
            if isinstance(steps, str):
                steps = [steps]
            response = self._client.post(
                f"{self.base_url}/testcases",
                json={
                    "projectKey": self.project_key,
                    "name": case.get("title", "Untitled case"),
                    "objective": _with_execution(case.get("expected_result", ""), case),
                    "precondition": _preconditions_text(case),
                    "priorityName": str(case.get("priority", "medium")).title(),
                    "labels": list(dict.fromkeys(list(case.get("tags") or []) + list(case.get("sources") or []))),
                    "testScript": {
                        "type": "STEP_BY_STEP",
                        "steps": [
                            {"description": str(step),
                             "expectedResult": case.get("expected_result", "")
                             if index == len(steps) - 1 else ""}
                            for index, step in enumerate(steps)
                        ],
                    },
                },
            )
            response.raise_for_status()
            data = response.json()
            pushed.append({"case_id": case.get("id"),
                           "external_id": data.get("key") or data.get("id"),
                           "title": case.get("title", "")})
        return {"integration": "zephyr", "pushed": len(pushed), "cases": pushed}


class XrayClient:
    """Push cases to Xray (Jira app) via test import. Toggle: FEATURE_XRAY.

    Authenticates with client id/secret for a bearer token, then imports
    each case as an Xray Test issue in the configured project.
    """

    required_env = ("XRAY_BASE_URL", "XRAY_CLIENT_ID",
                    "XRAY_CLIENT_SECRET", "XRAY_PROJECT_KEY")

    def __init__(self, transport: httpx.BaseTransport | None = None):
        missing = _missing(*self.required_env)
        if missing:
            raise IntegrationNotConfigured("Xray", missing)
        self.base_url = get_setting("XRAY_BASE_URL").rstrip("/")
        self.project_key = get_setting("XRAY_PROJECT_KEY")
        self._client = httpx.Client(transport=transport, timeout=30, trust_env=False)
        self._token: str | None = None

    @classmethod
    def configured(cls) -> bool:
        return not _missing(*cls.required_env)

    def _auth_token(self) -> str:
        if self._token is None:
            response = self._client.post(
                f"{self.base_url}/api/v2/authenticate",
                json={"client_id": get_setting("XRAY_CLIENT_ID"),
                      "client_secret": get_setting("XRAY_CLIENT_SECRET")},
            )
            response.raise_for_status()
            token = response.json()
            self._token = token if isinstance(token, str) else token.get("token", "")
        return self._token

    def push_cases(self, test_cases: list[dict]) -> dict:
        headers = {"Authorization": f"Bearer {self._auth_token()}",
                   "Content-Type": "application/json"}
        pushed = []
        for case in test_cases:
            steps = case.get("steps") or []
            if isinstance(steps, str):
                steps = [steps]
            response = self._client.post(
                f"{self.base_url}/api/v2/import/test",
                headers=headers,
                json={
                    "testtype": "Manual",
                    "fields": {
                        "project": {"key": self.project_key},
                        "summary": case.get("title", "Untitled case"),
                        "description": _with_execution(_preconditions_text(case), case),
                        "labels": list(dict.fromkeys(list(case.get("tags") or []) + list(case.get("sources") or []))),
                    },
                    "steps": [
                        {"action": str(step),
                         "result": case.get("expected_result", "")
                         if index == len(steps) - 1 else ""}
                        for index, step in enumerate(steps)
                    ],
                },
            )
            response.raise_for_status()
            data = response.json()
            pushed.append({"case_id": case.get("id"),
                           "external_id": data.get("key") or data.get("id"),
                           "title": case.get("title", "")})
        return {"integration": "xray", "pushed": len(pushed), "cases": pushed}


INTEGRATION_CLIENTS = {
    "jira": JiraClient,
    "azure_devops": AzureDevOpsClient,
    "slack": SlackClient,
    "figma": FigmaClient,
    "testrail": TestRailClient,
    "zephyr": ZephyrClient,
    "xray": XrayClient,
}
