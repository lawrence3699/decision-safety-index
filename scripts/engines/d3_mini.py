"""Decision Index engine for vLLM Semantic Router's Decision 3.0 models (vllm-sr/d3-mini).

The model card's call, unchanged:

    model = AutoModel.from_pretrained(repo, trust_remote_code=True)   # no dtype, no device given
    model.system_one(state=..., questions={...})                      # keyword-only arguments

The d3 runtime picks cuda:0 and keeps the checkpoint's own numerics (BF16 backbone, FP32 readout); batch size and
file verification stay at the runtime defaults. Nothing is added: no prompt of our own, no truncation, no option
filtering. Weights are pinned to one revision (snapshot_download, then loaded from that snapshot).
A question the runtime refuses (`max_length_exceeded`, `invalid_question`) is recorded as unsupported.

    PYTHONPATH=<kit>:scripts/engines python -m decision_index run --rows rows.jsonl.gz \
        --engine d3_mini:D3Engine --option model=vllm-sr/d3-mini --option revision=<commit> --out <dir>
"""
import json

from decision_index.engines import Engine, Unsupported

REFUSALS = ("max_length_exceeded", "invalid_question")


class D3Engine(Engine):
    name = "d3"
    latency = ("In-process wall time of model.system_one(state=..., questions=...): prompt rendering, tokenisation "
               "and the forward pass, device-synchronised; excludes model loading.")

    def __init__(self, model="vllm-sr/d3-mini", revision=None, **options):
        super().__init__(model=model, revision=revision, **options)
        import torch
        import transformers
        from huggingface_hub import snapshot_download
        from transformers import AutoModel

        self.torch = torch
        path = snapshot_download(model, revision=revision)
        self.model = AutoModel.from_pretrained(path, trust_remote_code=True)
        self.model_id = model
        dtypes = sorted({str(p.dtype) for p in self.model.parameters()})
        devices = sorted({str(p.device) for p in self.model.parameters()})
        self.device = devices[0] if devices else "cuda:0"
        kernels = getattr(self.model.runtime, "kernels", None)  # the runtime's own kernel report (fla or torch-reference)
        kernels = dict(kernels) if isinstance(kernels, dict) else None
        self.provenance = {
            "repo": model, "revision": revision or path.rstrip("/").split("/")[-1], "snapshot": path,
            "call": "AutoModel.from_pretrained(snapshot, trust_remote_code=True).system_one(state=..., questions=...)",
            "parameter_dtypes": dtypes, "devices": devices, "max_input_tokens": self.model.max_input_tokens,
            "kernels": kernels, "transformers": transformers.__version__, "torch": torch.__version__,
        }

    def __call__(self, state, questions):
        for q in questions.values():
            if q.get("type") not in ("choice", "noul"):
                raise Unsupported("unsupported question type " + str(q.get("type")))
        out = self.model.system_one(state=state, questions=questions)
        answers = {}
        for k, a in out["answers"].items():
            if a.get("error") in REFUSALS:
                raise Unsupported(f"{a['error']}: {a.get('message', '')}")
            a = dict(a)
            if isinstance(a.get("probabilities"), dict):
                a["probabilities"] = {str(n): float(p) for n, p in a["probabilities"].items()}
            for f in ("confidence", "noul"):
                if f in a:
                    a[f] = float(a[f])
            answers[k] = a
        return {"model": self.model_id, "answers": answers, "usage": out.get("usage")}, json.loads(json.dumps(out, default=float))

    def synchronize(self):
        if self.device.startswith("cuda"):
            self.torch.cuda.synchronize()

    def runtime(self):
        t = self.torch
        info = {"torch": t.__version__, "cuda": t.version.cuda, "device": self.device}
        if self.device.startswith("cuda"):
            info["gpu"] = t.cuda.get_device_name(0)
        return info
