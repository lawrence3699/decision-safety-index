# -*- coding: utf-8 -*-
"""Turn a "Submit a model" issue form into submissions/<id>.json.

The issue body is untrusted text. It is read from the environment (never from a shell argument),
split on the form's `### <label>` headings, and every value goes through the same schema check as a
pull request. Nothing from the issue is executed.

Inputs (environment): ISSUE_BODY, ISSUE_AUTHOR. Writes the file under submissions/ and, to
$GITHUB_OUTPUT, `id` (schema-checked) and `ok`. On errors writes intake-errors.md and exits 1.
"""
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import submission_schema as S  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
# form label -> field
LABELS = {
    "Submission id": "id", "Model name": "name", "Organisation or author": "org", "Kind": "kind", "Access": "access",
    "Parameters (billions)": "params_b", "Model URL": "model_url", "Results URL": "results_url", "Engine": "engine",
    "Engine commit or API model version": "engine_commit", "Hardware": "hardware", "Settings (JSON object)": "settings",
    "Were the public items used for tuning?": "tuned_on_public", "Date of the run": "date", "Notes": "notes",
}
NO_RESPONSE = "_No response_"


def parse_form(body):
    out, current = {}, None
    for line in body.replace("\r\n", "\n").split("\n"):
        m = re.match(r"^###\s+(.*?)\s*$", line)
        if m:
            current = LABELS.get(m.group(1))
            if current:
                out[current] = []
            continue
        if current:
            out[current].append(line)
    return {k: "\n".join(v).strip() for k, v in out.items()}


def main():
    body = os.environ.get("ISSUE_BODY", "")[:20000]
    author = os.environ.get("ISSUE_AUTHOR", "")
    raw = parse_form(body)
    errors = []

    def get(key, default=""):
        v = raw.get(key, default)
        return "" if v == NO_RESPONSE else v

    params = get("params_b")
    try:
        params_b = None if params == "" else float(params)
    except ValueError:
        params_b = None
        errors.append("`Parameters (billions)` must be a number or empty")
    settings_text = re.sub(r"^```[a-zA-Z]*\n|\n```$", "", get("settings")).strip()
    try:
        settings = json.loads(settings_text) if settings_text else {}
    except ValueError:
        settings = {}
        errors.append("`Settings` must be a JSON object, for example {\"dtype\": \"bfloat16\"}")
    tuned = get("tuned_on_public").lower()
    sub = {
        "id": get("id"), "name": get("name"), "org": get("org"), "kind": get("kind"), "access": get("access"),
        "params_b": params_b, "model_url": get("model_url"), "results_url": get("results_url"), "engine": get("engine"),
        "engine_commit": get("engine_commit"), "hardware": get("hardware"), "settings": settings,
        "tuned_on_public": tuned.startswith("yes"), "verified": "community", "maintainer_model": False,
        "submitted_by": author, "date": get("date"), "notes": get("notes"),
    }
    if tuned[:3] not in ("yes", "no"):
        errors.append("answer the tuning question with Yes or No")
    errors += S.validate(sub, from_outside=True)
    sid = sub["id"] if isinstance(sub["id"], str) and S.ID_RE.match(sub["id"]) else ""
    target = ROOT / "submissions" / f"{sid}.json"
    if sid and target.exists():
        errors.append(f"`submissions/{sid}.json` already exists; choose another id, or open a pull request to update the entry")
    ok = not errors
    if ok:
        target.write_text(json.dumps(sub, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("wrote", target.relative_to(ROOT))
    else:
        Path("intake-errors.md").write_text(
            "Thanks for the submission. The form could not be turned into a submission file:\n\n"
            + "\n".join(f"- {S.md_escape(e, 300)}" for e in errors[:20])
            + "\n\nEdit the issue to fix these points; the check runs again on every edit.\n", encoding="utf-8")
        print("\n".join(errors))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"ok={'true' if ok else 'false'}\nid={sid if ok else ''}\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
