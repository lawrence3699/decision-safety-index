# -*- coding: utf-8 -*-
"""Read the pull request number handed over by the unprivileged run and verify it.

The hand-off file is untrusted (a pull request can change the workflow that wrote it), so:
  - it must contain digits only;
  - for runs triggered by `pull_request`, the head commit of that pull request must be the commit
    the unprivileged run was started for. This stops a run from pointing the report at another PR.
Runs started by `workflow_dispatch` come from someone with write access and skip the commit check.

Inputs (environment): GH_TOKEN, REPO, RUN_EVENT, RUN_HEAD_SHA. Writes `number` and `head_sha` to $GITHUB_OUTPUT.
"""
import json
import os
import re
import sys
import urllib.request
from pathlib import Path


def main():
    raw = Path("handoff/pr_number.txt").read_text(encoding="utf-8", errors="replace").strip()
    if not re.match(r"^[1-9][0-9]{0,8}$", raw):
        print("hand-off does not contain a pull request number", file=sys.stderr)
        return 1
    repo = os.environ["REPO"]
    if not re.match(r"^[A-Za-z0-9._-]{1,100}/[A-Za-z0-9._-]{1,100}$", repo):
        return 1
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/pulls/{raw}", headers={
        "Authorization": "Bearer " + os.environ["GH_TOKEN"], "Accept": "application/vnd.github+json", "User-Agent": "dsi-ci"})
    with urllib.request.urlopen(req, timeout=30) as r:
        pr = json.load(r)
    head = pr["head"]["sha"]
    if not re.match(r"^[0-9a-f]{40}$", head):
        return 1
    if pr.get("state") != "open":
        print("pull request is not open", file=sys.stderr)
        return 1
    if os.environ.get("RUN_EVENT") != "workflow_dispatch" and head != os.environ.get("RUN_HEAD_SHA"):
        print("the pull request head does not match the commit of the triggering run", file=sys.stderr)
        return 1
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
        f.write(f"number={raw}\nhead_sha={head}\n")
    print("pull request", raw, head)
    return 0


if __name__ == "__main__":
    sys.exit(main())
