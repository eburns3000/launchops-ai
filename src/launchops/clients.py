"""Jira and GitHub over plain HTTPS. Both look before they create, so a retry never makes a duplicate."""
import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request


class ServiceError(Exception):
    """The other system failed or could not be reached. The workflow retries, then escalates."""


def call(method, url, headers, body=None, timeout=20):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data, {"content-type": "application/json", "accept": "application/json", "user-agent": "launchops-ai", **headers}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raise ServiceError(f"HTTP {e.code} from {urllib.parse.urlsplit(url).netloc}") from e
    except OSError as e:
        raise ServiceError(f"{type(e).__name__} reaching {urllib.parse.urlsplit(url).netloc}") from e


def paragraph(text):
    return {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": text[:3000]}]}]}


class Jira:
    def __init__(self, secret):
        self.base, self.project = os.environ["JIRA_BASE_URL"].rstrip("/"), os.environ["JIRA_PROJECT"]
        self.h = {"authorization": "Basic " + base64.b64encode(f"{secret['email']}:{secret['token']}".encode()).decode()}

    def find(self, label):
        jql = urllib.parse.quote(f'project = "{self.project}" AND labels = "{label}"')
        issues = call("GET", f"{self.base}/rest/api/3/search/jql?jql={jql}&fields=status&maxResults=1", self.h).get("issues", [])
        return issues[0]["key"] if issues else None

    def account(self, email):
        """The Jira account for this exact email, or None. Never guesses between people."""
        users = call("GET", f"{self.base}/rest/api/3/user/search?query={urllib.parse.quote(email)}", self.h)
        exact = [u for u in users if u.get("emailAddress", "").lower() == email.lower()]
        return exact[0]["accountId"] if len(exact) == 1 else None

    def create(self, summary, text, label, owner, due, defect):
        f = {"project": {"key": self.project}, "summary": summary[:250], "description": paragraph(text), "labels": [label, "launchops-defect" if defect else "launchops-task"],
             "issuetype": {"name": os.environ.get("JIRA_DEFECT_TYPE", "Task") if defect else "Task"}, "duedate": due}
        account = self.account(owner)
        if account:
            f["assignee"] = {"accountId": account}
        return call("POST", f"{self.base}/rest/api/3/issue", self.h, {"fields": f})["key"], bool(account)

    def comment(self, key, text):
        call("POST", f"{self.base}/rest/api/3/issue/{key}/comment", self.h, {"body": paragraph(text)})

    def status(self, key):
        return call("GET", f"{self.base}/rest/api/3/issue/{key}?fields=status", self.h)["fields"]["status"]["statusCategory"]["key"]


class GitHub:
    def __init__(self, secret):
        self.base = os.environ.get("GITHUB_API_URL", "https://api.github.com") + "/repos/" + os.environ["LAUNCHOPS_REPO"]
        self.h = {"authorization": "Bearer " + secret["token"], "x-github-api-version": "2022-11-28"}

    def find_run(self, workflow, marker):
        runs = call("GET", f"{self.base}/actions/workflows/{workflow}/runs?event=workflow_dispatch&per_page=50", self.h).get("workflow_runs", [])
        return next((r for r in runs if marker in (r.get("display_title") or "")), None)

    def dispatch(self, workflow, marker, inputs):
        if not self.find_run(workflow, marker):
            call("POST", f"{self.base}/actions/workflows/{workflow}/dispatches", self.h, {"ref": "main", "inputs": inputs})

    def run(self, run_id):
        return call("GET", f"{self.base}/actions/runs/{int(run_id)}", self.h)
