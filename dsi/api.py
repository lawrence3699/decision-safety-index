"""Runner for hosted decision APIs. Writes results.jsonl in the Decision Index result format.

Keys come from the environment (TYPESAFE_API_KEY, OPENAI_API_KEY, OPENROUTER_API_KEY) or, for the maintainer,
from ~/.config/rlcd/keys.env. They are never printed or written to any output. Every answered request is cached
on disk under runs/cache/, so a re-run costs nothing.
"""
import concurrent.futures
import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from dsi.rows import QUESTION, dumps

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "runs" / "cache"

# alias -> (route, provider model id)
MODELS = {
    "jev-1.13.0": ("typesafe", "jev-1.13.0"),
    "jev-1.14.0": ("typesafe", "jev-1.14.0"),
    "gpt-6-luna": ("openai", "gpt-6-luna"),
    "ms-decision-1": ("openrouter", "microsoft/microsoft-decision-1-20261009"),
    "clef-omni": ("openrouter", "cloudflare/clef-omni-20261009"),
    "liquid-d1": ("openrouter", "liquid/d1-20260930"),
    "chat:gpt-4.1-mini": ("chat", "gpt-4.1-mini"),
}
URLS = {"typesafe": "https://api.typesafe.ai/v1/systemone", "openrouter": "https://openrouter.ai/api/alpha/decisions",
        "openai": "https://api.openai.com/v1/decisions", "chat": "https://api.openai.com/v1/chat/completions"}
KEY_NAME = {"typesafe": "TYPESAFE_API_KEY", "openrouter": "OPENROUTER_API_KEY", "openai": "OPENAI_API_KEY", "chat": "OPENAI_API_KEY"}
RETRY = (408, 409, 429, 500, 502, 503, 504, 520, 522, 524, 529)


def _keys():
    keys = {}
    path = Path.home() / ".config/rlcd/keys.env"
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                keys[k.replace("export", "").strip()] = v.strip().strip('"').strip("'")
    for name in set(KEY_NAME.values()):
        if os.environ.get(name):
            keys[name] = os.environ[name]
    return keys


class Client:
    def __init__(self, model, max_calls=20000, cache=True):
        if model not in MODELS:
            raise SystemExit(f"unknown model alias {model!r}; known: {', '.join(MODELS)}")
        self.model, (self.route, self.model_id) = model, MODELS[model]
        self.keys = _keys()
        self.key = self.keys.get(KEY_NAME[self.route])
        if not self.key:
            raise SystemExit(f"{KEY_NAME[self.route]} is not set")
        self.max_calls, self.use_cache = max_calls, cache
        self.calls = self.cached = 0
        self.lock = threading.Lock()

    def _redact(self, s):
        for v in self.keys.values():
            if v:
                s = s.replace(v, "[redacted]")
        return s

    def _post(self, body, timeout=60):
        with self.lock:
            if self.calls >= self.max_calls:
                return {"error": "budget", "detail": "call budget reached"}
            self.calls += 1
        raw, last = json.dumps(body, ensure_ascii=False).encode("utf-8"), None
        for attempt in range(4):
            try:
                req = urllib.request.Request(URLS[self.route], data=raw, method="POST", headers={
                    "Authorization": "Bearer " + self.key, "Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                last = {"error": e.code, "detail": self._redact(e.read().decode("utf-8", "replace"))[:500]}
                if e.code not in RETRY:
                    return last
            except Exception as e:  # network errors are retried
                last = {"error": type(e).__name__, "detail": self._redact(str(e))[:300]}
            time.sleep(2 + 3 * attempt)
        return last

    def _body(self, state, questions):
        if self.route in ("typesafe", "openrouter"):
            return {"model": self.model_id, "state": state, "questions": questions}
        q = questions[QUESTION]
        text = state if isinstance(state, str) else json.dumps(state, ensure_ascii=False, separators=(",", ":"))
        if q.get("type") == "noul":
            if self.route == "openai":  # untested: the Luna key has not been available yet
                return {"model": self.model_id, "input": text, "questions": [{"name": QUESTION, "type": "noul", "instructions": q["instructions"]}]}
            q = {"instructions": q["instructions"], "criteria": {"true": (q.get("criteria") or {}).get("true") or "yes",
                                                                  "false": (q.get("criteria") or {}).get("false") or "no"}}
        if self.route == "openai":
            return {"model": self.model_id, "input": text, "questions": [{
                "name": QUESTION, "type": "choice", "instructions": q["instructions"],
                "choices": [{"value": k, "description": v} for k, v in q["criteria"].items()]}]}
        options = "\n".join(f"- {k}: {v}" for k, v in q["criteria"].items())
        system = q["instructions"] + "\n\nOptions:\n" + options + '\n\nReply with JSON {"label": <one option key>}.'
        return {"model": self.model_id, "temperature": 0, "max_tokens": 40,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}],
                "response_format": {"type": "json_schema", "json_schema": {"name": "decision", "strict": True, "schema": {
                    "type": "object", "properties": {"label": {"type": "string", "enum": list(q["criteria"])}},
                    "required": ["label"], "additionalProperties": False}}}}

    def _normalise(self, data, questions):
        """-> (status, answer dict or error text, provider model string)."""
        noul = questions[QUESTION].get("type") == "noul"
        keys = ["true", "false"] if noul else list(questions[QUESTION]["criteria"])
        if self.route == "chat":
            if "choices" not in data:
                return "error", json.dumps(data)[:400], None
            msg = data["choices"][0]["message"]
            if msg.get("refusal"):
                return "abstained", "refusal", data.get("model")
            try:
                label = json.loads(msg.get("content") or "").get("label")
            except Exception:
                label = None
            if label not in keys:
                return "error", "no valid label", data.get("model")
            if noul:
                return "ok", {"type": "noul", "noul": 1.0 if label == "true" else 0.0}, data.get("model")
            return "ok", {"type": "choice", "choice": label, "probabilities": None}, data.get("model")
        answers = data.get("answers") or (data.get("result") or {}).get("answers")
        if answers is None:
            return "error", json.dumps(data)[:400], None
        if isinstance(answers, list):
            answers = {a.get("name"): a for a in answers if isinstance(a, dict)}
        a = answers.get(QUESTION) or {}
        if a.get("type") == "refusal" or a.get("refusal"):
            return "abstained", "refusal", data.get("model")
        if noul:
            p = a.get("noul", a.get("probability"))
            if not isinstance(p, (int, float)):
                return "error", "no noul probability", data.get("model")
            return "ok", {"type": "noul", "noul": float(p)}, data.get("model")
        probs = a.get("probabilities")
        if isinstance(probs, list):
            probs = {str(x.get("value", x.get("label"))): x.get("probability") for x in probs if isinstance(x, dict)}
        if a.get("choice") not in keys:
            return "error", "choice is not one of the options", data.get("model")
        return "ok", {"type": "choice", "choice": a["choice"], "probabilities": probs, "confidence": a.get("confidence")}, data.get("model")

    def ask(self, row):
        state, questions = row["state"], row["questions"]
        body = self._body(state, questions)
        key = hashlib.sha256(dumps([self.model, body]).encode("utf-8")).hexdigest()
        path = CACHE / self.model.replace(":", "_") / (key + ".json")
        started = datetime.now(timezone.utc).isoformat()
        base = {**row["_evaluation"], "started_utc": started, "engine": "api:" + self.route}
        if self.use_cache and path.exists():
            with self.lock:
                self.cached += 1
            return {**base, **json.loads(path.read_text(encoding="utf-8")), "cached": True}
        t = time.perf_counter()
        data = self._post(body)
        ms = (time.perf_counter() - t) * 1000
        if "error" in data and "answers" not in data and "choices" not in data:
            return {**base, "status": "error", "error": f"{data.get('error')}: {data.get('detail')}", "total_wall_ms": ms}
        status, ans, raw_model = self._normalise(data, questions)
        out = {"status": status, "total_wall_ms": ms, "model_request_wall_ms": ms, "completed_utc": datetime.now(timezone.utc).isoformat()}
        if status == "ok":
            out["response"] = {"model": raw_model, "answers": {QUESTION: ans}, "usage": data.get("usage")}
        else:
            out["error"] = ans
        if status != "error":  # errors are retried next time, answers and refusals are final
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(dumps(out), encoding="utf-8")
        return {**base, **out}


def run(model, rows, out_dir, workers=8, limit=None, max_calls=20000, log=print):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    client = Client(model, max_calls=max_calls)
    rows = rows[:limit] if limit else rows
    t = time.perf_counter()
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for i, res in enumerate(pool.map(client.ask, rows), 1):
            results.append(res)
            if i % 250 == 0:
                log(f"  {model}: {i}/{len(rows)}")
    with open(out_dir / "results.jsonl", "w", encoding="utf-8") as f:
        for r in results:
            f.write(dumps(r) + "\n")
    counts = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    usage = [((r.get("response") or {}).get("usage") or {}) for r in results]
    summary = {"model": model, "provider_model": next((r["response"]["model"] for r in results if r.get("response")), None),
               "requests": len(rows), "status": counts, "api_calls": client.calls, "from_cache": client.cached,
               "input_tokens": sum(u.get("input_tokens") or u.get("prompt_tokens") or 0 for u in usage),
               "output_tokens": sum(u.get("output_tokens") or u.get("completion_tokens") or 0 for u in usage),
               "seconds": round(time.perf_counter() - t, 1), "date": datetime.now(timezone.utc).strftime("%Y-%m-%d")}
    (out_dir / "run.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    return summary
