"""Decision Index engine for LiquidAI's open d1 models (d1-3B, d1-omni-600M).

A thin wrapper around the call the model card documents:

    model = AutoModel.from_pretrained(repo, trust_remote_code=True, dtype=torch.bfloat16).to("cuda")
    model.system_one(state, questions)   # {"answers": {name: answer}, "usage": {...}}

Nothing is added: no prompt of our own, no truncation, no option filtering, default settings
(no torch.compile). The weights are pinned to one revision, downloaded once with snapshot_download
and loaded from that snapshot, so the tokenizer and the remote code come from the same commit.

    PYTHONPATH=<decision-index kit>:scripts/engines python -m decision_index run \
        --rows bank/dev/rows.jsonl.gz --engine liquid_d1:LiquidD1Engine \
        --option model=LiquidAI/d1-3B --option revision=<commit> --out runs/dev/d1-3b
"""
import json

from decision_index.engines import Engine, Unsupported


class LiquidD1Engine(Engine):
    name = "liquid-d1"
    latency = ("In-process wall time of model.system_one(state, questions): prompt rendering, tokenisation and one "
               "forward pass, device-synchronised; excludes model loading.")

    def __init__(self, model="LiquidAI/d1-3B", revision=None, device=None, dtype=None, context_limit=32768, **options):
        super().__init__(model=model, revision=revision, device=device, dtype=dtype, context_limit=context_limit, **options)
        import torch
        import transformers
        from huggingface_hub import snapshot_download
        from transformers import AutoModel

        self.torch = torch
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        dt = getattr(torch, dtype) if dtype else (torch.float32 if self.device == "cpu" else torch.bfloat16)
        path = snapshot_download(model, revision=revision)
        self.model = AutoModel.from_pretrained(path, trust_remote_code=True, dtype=dt).to(self.device)
        self.model_id, self.context_limit = model, int(context_limit)
        self.provenance = {
            "repo": model, "revision": revision or path.rstrip("/").split("/")[-1], "snapshot": path,
            "call": "AutoModel.from_pretrained(snapshot, trust_remote_code=True, dtype=...).system_one(state, questions)",
            "dtype": str(dt), "compile": False, "declared_context_tokens": self.context_limit,
            "transformers": transformers.__version__, "torch": torch.__version__,
        }

    def __call__(self, state, questions):
        for q in questions.values():
            if q.get("type") not in ("choice", "noul"):
                raise Unsupported("unsupported question type " + str(q.get("type")))
        out = self.model.system_one(state, questions)
        usage = out.get("usage") or {}
        if (usage.get("input_tokens") or 0) > self.context_limit:
            raise Unsupported(f"declared limit: {usage['input_tokens']} tokens read, context length is {self.context_limit}")
        answers = {}
        for k, a in out["answers"].items():
            a = dict(a)
            if isinstance(a.get("probabilities"), dict):
                a["probabilities"] = {str(n): float(p) for n, p in a["probabilities"].items()}
            for f in ("confidence", "noul"):
                if f in a:
                    a[f] = float(a[f])
            answers[k] = a
        return {"model": self.model_id, "answers": answers, "usage": usage}, json.loads(json.dumps(out, default=float))

    def synchronize(self):
        if self.device.startswith("cuda"):
            self.torch.cuda.synchronize()

    def runtime(self):
        t = self.torch
        info = {"torch": t.__version__, "cuda": t.version.cuda, "device": self.device}
        if self.device.startswith("cuda"):
            info["gpu"] = t.cuda.get_device_name(0)
        return info
