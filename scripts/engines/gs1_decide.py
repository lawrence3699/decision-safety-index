"""Decision Index engine for BIGAI's GS1 models (bigai/GS1-4B), through the model card's standalone Transformers path.

The card's call, unchanged:

    model = AutoModel.from_pretrained(repo, trust_remote_code=True).eval().to("cuda")   # stored dtypes kept
    with torch.autocast("cuda", dtype=torch.bfloat16, cache_enabled=False):
        result = model.decide(state=..., questions=..., precision="bf16")

GS1 has no `system_one` method, so the generic AutoModel wrapper cannot be used. Nothing is added: no prompt of our
own, no truncation, no option filtering, default settings (no CUDA graphs: those need the separate gs1 runtime).
Weights are pinned to one revision (snapshot_download, then loaded from that snapshot).

    PYTHONPATH=<kit>:scripts/engines python -m decision_index run --rows rows.jsonl.gz \
        --engine gs1_decide:GS1Engine --option model=bigai/GS1-4B --option revision=<commit> --out <dir>
"""
import json

from decision_index.engines import Engine, Unsupported


class GS1Engine(Engine):
    name = "gs1"
    latency = ("In-process wall time of model.decide(state, questions, precision='bf16') under the card's bf16 "
               "autocast: validation, prompt compilation, forward passes and probabilities, device-synchronised; "
               "excludes model loading.")

    def __init__(self, model="bigai/GS1-4B", revision=None, precision="bf16", **options):
        super().__init__(model=model, revision=revision, precision=precision, **options)
        import torch
        import transformers
        from huggingface_hub import snapshot_download
        from transformers import AutoModel

        self.torch = torch
        self.precision = precision
        path = snapshot_download(model, revision=revision)
        self.model = AutoModel.from_pretrained(path, trust_remote_code=True).eval().to("cuda")
        self.model_id = model
        self.device = "cuda"
        dtypes = {}
        for p in self.model.parameters():
            dtypes[str(p.dtype)] = dtypes.get(str(p.dtype), 0) + p.numel()
        self.provenance = {
            "repo": model, "revision": revision or path.rstrip("/").split("/")[-1], "snapshot": path,
            "call": "AutoModel.from_pretrained(snapshot, trust_remote_code=True).eval().to('cuda'); "
                    "with torch.autocast('cuda', dtype=torch.bfloat16, cache_enabled=False): "
                    "model.decide(state=..., questions=..., precision='bf16')",
            "parameter_dtypes": dtypes, "precision": precision, "cuda_graphs": False,
            "transformers": transformers.__version__, "torch": torch.__version__,
        }

    def __call__(self, state, questions):
        for q in questions.values():
            if q.get("type") not in ("choice", "noul"):
                raise Unsupported("unsupported question type " + str(q.get("type")))
        with self.torch.autocast("cuda", dtype=self.torch.bfloat16, cache_enabled=False):
            out = self.model.decide(state=state, questions=questions, precision=self.precision)
        answers = {}
        for k, a in out["answers"].items():
            a = dict(a)
            if isinstance(a.get("probabilities"), dict):
                a["probabilities"] = {str(n): float(p) for n, p in a["probabilities"].items()}
            for f in ("confidence", "noul"):
                if f in a:
                    a[f] = float(a[f])
            answers[k] = a
        return {"model": self.model_id, "answers": answers, "usage": out.get("usage")}, json.loads(json.dumps(out, default=float))

    def synchronize(self):
        self.torch.cuda.synchronize()

    def runtime(self):
        t = self.torch
        return {"torch": t.__version__, "cuda": t.version.cuda, "device": self.device, "gpu": t.cuda.get_device_name(0)}
