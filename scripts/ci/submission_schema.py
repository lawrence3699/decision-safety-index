# -*- coding: utf-8 -*-
"""Schema of a submission file (submissions/<id>.json). Standard library only.

Used by the CI helpers. Everything here treats the file as untrusted data: values are
type-checked, length-limited and matched against strict patterns before any use.
"""
import json
import re

ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HANDLE_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
# https://huggingface.co/datasets/<owner>/<name>[/tree/<revision>[/<folder>]]
RESULTS_URL_RE = re.compile(
    r"^https://huggingface\.co/datasets/"
    r"(?P<owner>[A-Za-z0-9][A-Za-z0-9._-]{0,95})/(?P<name>[A-Za-z0-9][A-Za-z0-9._-]{0,95})"
    r"(?:/tree/(?P<revision>[A-Za-z0-9][A-Za-z0-9._-]{0,63})(?:/(?P<folder>[A-Za-z0-9._/-]{1,200}))?)?/?$"
)
URL_RE = re.compile(r"^https://[A-Za-z0-9.-]+(?::\d+)?(?:/[^\s<>\"'`\\]*)?$")

KINDS = ("decision", "chat", "baseline")
ACCESS = ("api", "open")
VERIFIED = ("verified", "community", "baseline")

FIELDS = ["id", "name", "org", "kind", "access", "params_b", "model_url", "results_url", "engine", "engine_commit",
          "hardware", "settings", "tuned_on_public", "verified", "maintainer_model", "submitted_by", "date", "notes"]
MAX_FILE_BYTES = 20_000


def parse_results_url(url):
    """-> {'owner', 'name', 'revision', 'folder'} or None. Rejects '..' path parts."""
    m = RESULTS_URL_RE.match(url) if isinstance(url, str) else None
    if not m:
        return None
    folder = (m.group("folder") or "").strip("/")
    if any(part in ("", ".", "..") for part in folder.split("/")) and folder:
        return None
    return {"owner": m.group("owner"), "name": m.group("name"), "revision": m.group("revision") or "main", "folder": folder}


def _text(errors, d, key, max_len, allow_empty=False):
    v = d.get(key)
    if not isinstance(v, str):
        errors.append(f"`{key}` must be a string")
        return
    if not allow_empty and not v.strip():
        errors.append(f"`{key}` must not be empty")
    if len(v) > max_len:
        errors.append(f"`{key}` is longer than {max_len} characters")
    if any(ord(c) < 32 and c not in "\n\t" for c in v):
        errors.append(f"`{key}` contains control characters")


def validate(d, expected_id=None, from_outside=True):
    """-> list of error strings (empty when the submission is well-formed).

    from_outside=True applies the rules for files that arrive by PR or issue form:
    `verified` must be `community`, `kind` must not be `baseline`, `maintainer_model` must be false.
    Maintainers change those fields by hand afterwards.
    """
    errors = []
    if not isinstance(d, dict):
        return ["the file must contain one JSON object"]
    missing = [k for k in FIELDS if k not in d]
    extra = [k for k in d if k not in FIELDS]
    if missing:
        errors.append("missing fields: " + ", ".join(missing))
    if extra:
        errors.append("unknown fields: " + ", ".join(sorted(str(k)[:40] for k in extra)))
    if missing:
        return errors
    if not isinstance(d["id"], str) or not ID_RE.match(d["id"]):
        errors.append("`id` must match ^[a-z0-9][a-z0-9._-]{1,63}$")
    elif expected_id is not None and d["id"] != expected_id:
        errors.append("`id` must equal the file name without .json")
    _text(errors, d, "name", 80)
    _text(errors, d, "org", 80)
    _text(errors, d, "engine", 200)
    _text(errors, d, "engine_commit", 80, allow_empty=True)
    _text(errors, d, "hardware", 120)
    _text(errors, d, "notes", 1000, allow_empty=True)
    if d["kind"] not in KINDS:
        errors.append("`kind` must be one of: " + ", ".join(KINDS))
    if d["access"] not in ACCESS:
        errors.append("`access` must be one of: " + ", ".join(ACCESS))
    if d["verified"] not in VERIFIED:
        errors.append("`verified` must be one of: " + ", ".join(VERIFIED))
    p = d["params_b"]
    if p is not None and (isinstance(p, bool) or not isinstance(p, (int, float)) or not (0 < p < 10000)):
        errors.append("`params_b` must be a positive number (billions of parameters) or null")
    if not isinstance(d["model_url"], str) or not URL_RE.match(d["model_url"]) or len(d["model_url"]) > 300:
        errors.append("`model_url` must be an https URL")
    if parse_results_url(d["results_url"]) is None:
        errors.append("`results_url` must be a folder of a Hugging Face dataset: "
                      "https://huggingface.co/datasets/<owner>/<name>/tree/<revision>/<folder>")
    if not isinstance(d["settings"], dict):
        errors.append("`settings` must be an object")
    elif len(json.dumps(d["settings"])) > 4000:
        errors.append("`settings` is too large")
    for key in ("tuned_on_public", "maintainer_model"):
        if not isinstance(d[key], bool):
            errors.append(f"`{key}` must be true or false")
    if not isinstance(d["submitted_by"], str) or not HANDLE_RE.match(d["submitted_by"]):
        errors.append("`submitted_by` must be a GitHub handle")
    if not isinstance(d["date"], str) or not DATE_RE.match(d["date"]):
        errors.append("`date` must be YYYY-MM-DD")
    if from_outside:
        if d["verified"] != "community":
            errors.append("`verified` must be `community` in a submission; maintainers set `verified` after a hidden-half run")
        if d["kind"] == "baseline":
            errors.append("`kind: baseline` is reserved for maintainers")
        if d["maintainer_model"] is True:
            errors.append("`maintainer_model` is reserved for maintainers")
    return errors


def load_bytes(raw, expected_id=None, from_outside=True):
    """-> (submission dict or None, errors)."""
    if len(raw) > MAX_FILE_BYTES:
        return None, [f"the file is larger than {MAX_FILE_BYTES} bytes"]
    try:
        d = json.loads(raw.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        return None, ["not valid UTF-8 JSON: " + str(exc)[:200]]
    errors = validate(d, expected_id=expected_id, from_outside=from_outside)
    return (d if not errors else None), errors


def md_escape(value, max_len=200):
    """Make an untrusted value safe to show inside a Markdown table cell or inline text."""
    s = str(value).replace("\r", " ").replace("\n", " ")[:max_len]
    for ch in "\\`*_{}[]()<>#|!~@":
        s = s.replace(ch, "\\" + ch)
    return s
