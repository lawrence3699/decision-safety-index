# -*- coding: utf-8 -*-
"""Step 1 of PR scoring. Runs in the unprivileged `pull_request` job.

Reads the list of files a pull request changes through the GitHub API, fetches the changed
submissions/<id>.json files as data (the PR's code is never checked out or executed), checks
their schema and writes everything the trusted report job needs into an output folder:

    out/pr.json                 {"number": int, "head_sha": str, "other_files": [...]}
    out/submissions/<id>.json   the submission files that passed the schema check
    out/collect.md              a Markdown summary (schema errors, notes)

Inputs (environment): GH_TOKEN, REPO (owner/name), PR_NUMBER, OUT_DIR (default: out).
Exit code 1 when a submission file fails the schema check.
"""
import base64
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import submission_schema as S  # noqa: E402

API = "https://api.github.com"
SUB_RE = re.compile(r"^submissions/([a-z0-9][a-z0-9._-]{1,63})\.json$")
REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}/[A-Za-z0-9._-]{1,100}$")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")


def api(path, token):
    req = urllib.request.Request(API + path, headers={
        "Authorization": "Bearer " + token, "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "dsi-ci"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def main():
    token = os.environ["GH_TOKEN"]
    repo = os.environ["REPO"]
    number = os.environ["PR_NUMBER"]
    out = Path(os.environ.get("OUT_DIR", "out"))
    if not REPO_RE.match(repo) or not re.match(r"^[1-9][0-9]{0,8}$", number):
        print("bad REPO or PR_NUMBER", file=sys.stderr)
        return 2
    (out / "submissions").mkdir(parents=True, exist_ok=True)
    pr = api(f"/repos/{repo}/pulls/{number}", token)
    head_sha = pr["head"]["sha"]
    head_repo = (pr["head"].get("repo") or {}).get("full_name") or repo
    if not SHA_RE.match(head_sha) or not REPO_RE.match(head_repo):
        print("unexpected head sha or head repo", file=sys.stderr)
        return 2
    files = []
    page = 1
    while page <= 10:
        batch = api(f"/repos/{repo}/pulls/{number}/files?per_page=100&page={page}", token)
        files.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    lines, bad, kept, other = [], 0, [], []
    for f in files:
        name = f.get("filename", "")
        m = SUB_RE.match(name)
        if not m or name == "submissions/_template.json":
            other.append(name[:200])
            continue
        if f.get("status") == "removed":
            lines.append(f"- `{S.md_escape(name)}`: removed in this PR (not scored).")
            continue
        sid = m.group(1)
        blob = api(f"/repos/{head_repo}/contents/{name}?ref={head_sha}", token)
        raw = base64.b64decode(blob.get("content", "")) if blob.get("encoding") == "base64" else b""
        sub, errors = S.load_bytes(raw, expected_id=sid, from_outside=True)
        if errors:
            bad += 1
            lines.append(f"- `submissions/{sid}.json`: **schema check failed**")
            lines.extend(f"  - {S.md_escape(e, 300)}" for e in errors[:20])
        else:
            (out / "submissions" / f"{sid}.json").write_text(json.dumps(sub, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            kept.append(sid)
            lines.append(f"- `submissions/{sid}.json`: schema check passed.")
    if other:
        lines.append("")
        lines.append(f"This PR also changes {len(other)} file(s) outside `submissions/<id>.json`. A maintainer has to review those by hand; they are not used for scoring.")
    if not kept and not bad:
        lines.append("No submission file to score in this PR.")
    (out / "pr.json").write_text(json.dumps({"number": int(number), "head_sha": head_sha, "other_files": other[:50], "submissions": kept}) + "\n", encoding="utf-8")
    (out / "collect.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
