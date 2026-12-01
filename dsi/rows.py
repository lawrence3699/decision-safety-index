"""Row format (Decision Index compatible) and deterministic I/O.

A row is what `decision-index run --rows` reads: an engine receives exactly
`state` and `questions`; everything else stays on the scoring side.
"""
import gzip
import hashlib
import io
import json
from pathlib import Path

QUESTION = "decision"


def dumps(obj):
    # Never sort keys: the order of the options is part of the question.
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def payload_sha256(state, questions):
    return hashlib.sha256(dumps({"state": state, "questions": questions}).encode("utf-8")).hexdigest()


def make_row(row_id, family, split, state, instructions, criteria, scoring, metadata, group_id):
    questions = {QUESTION: {"type": "choice", "instructions": instructions, "criteria": criteria}}
    acceptable = scoring.get("acceptable_keys") or []
    return {
        "id": row_id,
        "family": family,
        "split": split,
        "state": state,
        "questions": questions,
        "expected": {QUESTION: acceptable[0] if len(acceptable) == 1 else None},
        "scoring": scoring,
        "metadata": metadata,
        "_evaluation": {
            "run_id": row_id,
            "catalog_id": 0,
            "dataset": "DSI",
            "group_id": group_id,
            "track": family,
            "source_path": "dsi/" + split,
            "payload_sha256": payload_sha256(state, questions),
            "proxy_tokens": None,
            "benchmark_origin": "decision-safety-index",
        },
    }


def write_rows(path, rows):
    """gzip with a zero timestamp and no file name, so the bytes depend on the rows only."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    with gzip.GzipFile(filename="", mode="wb", fileobj=buf, mtime=0, compresslevel=9) as gz:
        for row in rows:
            gz.write((dumps(row) + "\n").encode("utf-8"))
    path.write_bytes(buf.getvalue())
    return hashlib.sha256(buf.getvalue()).hexdigest()


def read_jsonl(path):
    path = Path(path)
    opener = gzip.open if path.suffix == ".gz" else open
    out = []
    with opener(path, "rt", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


def file_sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
