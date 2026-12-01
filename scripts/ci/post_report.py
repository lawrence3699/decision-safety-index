# -*- coding: utf-8 -*-
"""Step 3 of PR scoring: post the report as a PR comment and set a commit status.

Runs in the trusted `workflow_run` job. This is the only step that holds a token with write access,
and it only sends text that the trusted scoring step produced.

Inputs (environment): GH_TOKEN, REPO, PR_NUMBER, HEAD_SHA, OUT_DIR (default: out), RUN_URL (optional).
"""
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

API = "https://api.github.com"
MARKER = "<!-- dsi-score-report -->"


def call(method, path, token, body=None):
    req = urllib.request.Request(API + path, method=method, data=None if body is None else json.dumps(body).encode(), headers={
        "Authorization": "Bearer " + token, "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "dsi-ci", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def main():
    token, repo = os.environ["GH_TOKEN"], os.environ["REPO"]
    number, sha = os.environ["PR_NUMBER"], os.environ["HEAD_SHA"]
    out = Path(os.environ.get("OUT_DIR", "out"))
    if not re.match(r"^[A-Za-z0-9._-]{1,100}/[A-Za-z0-9._-]{1,100}$", repo) or not re.match(r"^[1-9][0-9]{0,8}$", number) \
            or not re.match(r"^[0-9a-f]{40}$", sha):
        print("bad REPO, PR_NUMBER or HEAD_SHA", file=sys.stderr)
        return 2
    report = (out / "report.md").read_text(encoding="utf-8") if (out / "report.md").exists() else "The scoring step produced no report."
    result = json.loads((out / "result.json").read_text(encoding="utf-8")) if (out / "result.json").exists() else {"ok": False}
    body = MARKER + "\n" + report[:60000]
    # update our previous comment on this PR if there is one, otherwise create a new one
    existing = None
    for c in call("GET", f"/repos/{repo}/issues/{number}/comments?per_page=100", token):
        if isinstance(c.get("body"), str) and c["body"].startswith(MARKER) and (c.get("user") or {}).get("type") == "Bot":
            existing = c["id"]
    if existing:
        call("PATCH", f"/repos/{repo}/issues/comments/{existing}", token, {"body": body})
    else:
        call("POST", f"/repos/{repo}/issues/{number}/comments", token, {"body": body})
    status = {"state": "success" if result.get("ok") else "failure", "context": "dsi/score",
              "description": "Re-computed scores match" if result.get("ok") else "Submission check failed; see the PR comment"}
    run_url = os.environ.get("RUN_URL", "")
    if re.match(r"^https://github\.com/[A-Za-z0-9._/-]{1,200}$", run_url):
        status["target_url"] = run_url
    call("POST", f"/repos/{repo}/statuses/{sha}", token, status)
    print("posted:", status["state"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
