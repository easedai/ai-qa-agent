"""Integration clients: Jira, Azure DevOps, Slack and Figma.

Each client:
- is only constructed when its feature toggle is enabled (enforced by the
  API layer in ``app.main``),
- reads credentials from environment variables only, never from requests,
- reports which environment variables are missing by *name* (never values),
- accepts an ``httpx`` transport so it can be unit-tested without network.

The import clients normalise external work items into the shape the QA
agent already understands: ``{source, id, feature, requirement,
acceptance_criteria, url}``.
"""

from __future__ import annotations

import base64
import os
import re

import httpx


class IntegrationNotConfigured(RuntimeError):
    def __init__(self, integration: str, missing: list[str]):
        self.integration = integration
        self.missing = missing
        super().__init__(
            f"{integration} is enabled but not configured. "
            f"Set: {', '.join(missing)}"
        )


def _missing(*names: str) -> list[str]:
    return [name for name in names if not os.getenv(name)]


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


class JiraClient:
    """Import a Jira issue as a requirement. Toggle: FEATURE_JIRA."""

    required_env = ("JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN")

    def __init__(self, transport: httpx.BaseTransport | None = None):
        missing = _missing(*self.required_env)
        if missing:
            raise IntegrationNotConfigured("Jira", missing)
        self.base_url = os.environ["JIRA_BASE_URL"].rstrip("/")
        auth = base64.b64encode(
            f"{os.environ['JIRA_EMAIL']}:{os.environ['JIRA_API_TOKEN']}".encode()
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
        return {
            "source": "jira",
            "id": issue_key,
            "feature": fields.get("summary", issue_key),
            "requirement": description or fields.get("summary", ""),
            "acceptance_criteria": "",
            "url": f"{self.base_url}/browse/{issue_key}",
        }


class AzureDevOpsClient:
    """Import an Azure DevOps work item. Toggle: FEATURE_AZURE_DEVOPS."""

    required_env = ("AZURE_DEVOPS_ORG", "AZURE_DEVOPS_PROJECT", "AZURE_DEVOPS_PAT")

    def __init__(self, transport: httpx.BaseTransport | None = None):
        missing = _missing(*self.required_env)
        if missing:
            raise IntegrationNotConfigured("Azure DevOps", missing)
        self.org = os.environ["AZURE_DEVOPS_ORG"]
        self.project = os.environ["AZURE_DEVOPS_PROJECT"]
        auth = base64.b64encode(f":{os.environ['AZURE_DEVOPS_PAT']}".encode()).decode()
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
            "id": str(work_item_id),
            "feature": fields.get("System.Title", f"Work item {work_item_id}"),
            "requirement": _strip_html(fields.get("System.Description", "")),
            "acceptance_criteria": _strip_html(
                fields.get("Microsoft.VSTS.Common.AcceptanceCriteria", "")),
            "url": (f"https://dev.azure.com/{self.org}/{self.project}"
                    f"/_workitems/edit/{work_item_id}"),
        }


class SlackClient:
    """Send a message to Slack. Toggle: FEATURE_SLACK.

    Uses an incoming webhook when ``SLACK_WEBHOOK_URL`` is set, otherwise
    the Web API with ``SLACK_BOT_TOKEN`` + ``SLACK_CHANNEL``.
    """

    def __init__(self, transport: httpx.BaseTransport | None = None):
        self.webhook_url = os.getenv("SLACK_WEBHOOK_URL", "")
        self.bot_token = os.getenv("SLACK_BOT_TOKEN", "")
        self.channel = os.getenv("SLACK_CHANNEL", "")
        if not self.webhook_url and not (self.bot_token and self.channel):
            raise IntegrationNotConfigured(
                "Slack", ["SLACK_WEBHOOK_URL (or SLACK_BOT_TOKEN + SLACK_CHANNEL)"])
        self._client = httpx.Client(transport=transport, timeout=30)

    @classmethod
    def configured(cls) -> bool:
        return bool(os.getenv("SLACK_WEBHOOK_URL")
                    or (os.getenv("SLACK_BOT_TOKEN") and os.getenv("SLACK_CHANNEL")))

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
            headers={"X-Figma-Token": os.environ["FIGMA_ACCESS_TOKEN"]},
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
        return {
            "source": "figma",
            "id": file_key,
            "name": data.get("name", ""),
            "last_modified": data.get("lastModified", ""),
            "pages": pages,
            "frames": frames[:50],
            "url": f"https://www.figma.com/file/{file_key}",
            "ui_test_hint": (
                "Generate UI cases for each frame: layout, empty/error states, "
                "responsive behaviour and accessibility labels."
            ),
        }


INTEGRATION_CLIENTS = {
    "jira": JiraClient,
    "azure_devops": AzureDevOpsClient,
    "slack": SlackClient,
    "figma": FigmaClient,
}
