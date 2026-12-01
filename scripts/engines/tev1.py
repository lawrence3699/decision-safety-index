"""Decision Index engine for togethercomputer/Tev1-4B-experimental (in-process, local Transformers).

The authors publish the interface, not a local runtime: a fixed system instruction, a user message that
is the JSON of {"state", "question", "options": [{"label", "key", "description"}]}, thinking disabled,
and an answer constrained to the supplied option letters (examples/decide.py in their repository,
which calls their hosted endpoint with a regex over the letters and reads the token logprobs).

This engine builds the request with the authors' own `payload()` and scores it locally:

    state      -> state (unchanged; a JSON object stays a JSON object)
    question   -> the question's `instructions`
    options    -> the criteria in their given order, labelled A, B, C, ...

It renders the checkpoint's chat template with enable_thinking=False, runs one forward pass and takes
the next-token logits of the option letters. The choice is the most likely letter (what regex-constrained
greedy decoding returns); the probabilities are the softmax over the allowed letters. The authors say
these are model preferences, not calibrated confidence.

    PYTHONPATH=<decision-index kit>:<this folder> python -m decision_index run \
        --engine tev1:Tev1Engine --option model=/content/dsi/models/Tev1-4B-experimental \
        --option repo=/content/dsi/tev1 --option revision=<weights revision> \
        --rows rows.jsonl.gz --out out/tev1-4b

Declared limits (the authors' payload() refuses anything else): 2-24 options, one question per request.
"""
import sys
from pathlib import Path

from decision_index.engines import Engine, Unsupported

LABELS = "ABCDEFGHIJKLMNOPQRSTUVWX"


class Tev1Engine(Engine):
    name = "tev1"
    latency = ("In-process request wall time: request construction with the authors' payload(), chat template, "
               "tokenisation and one causal forward pass; excludes model loading.")

    def __init__(self, model, repo, device="cuda", dtype="bfloat16", revision=None, code_commit=None, **options):
        super().__init__(**options)
        import torch
        from transformers import AutoTokenizer

        sys.path.insert(0, str(Path(repo).resolve()))
        from examples.decide import SYSTEM, payload  # the authors' request builder

        self.torch, self.payload, self.system = torch, payload, SYSTEM
        self.device = device
        self.tok = AutoTokenizer.from_pretrained(model)
        try:
            from transformers import Qwen3_5ForConditionalGeneration as Loader
        except ImportError:  # older Transformers: fall back to the generic loader
            from transformers import AutoModelForImageTextToText as Loader
        self.model = Loader.from_pretrained(model, dtype=getattr(torch, dtype)).to(device).eval()
        self.limit = getattr(getattr(self.model.config, "text_config", self.model.config), "max_position_embeddings", None)
        self.letter_ids = {}
        for label in LABELS:
            ids = self.tok.encode(label, add_special_tokens=False)
            if len(ids) != 1:
                raise ValueError(f"option letter {label!r} is not a single token")
            self.letter_ids[label] = ids[0]
        self.model_id = str(model)
        self.provenance = {
            "kind": "local Transformers scoring of the authors' published request format",
            "repo": "togethercomputer/Tev1-4B-experimental",
            "revision": revision,
            "code": "https://github.com/togethercomputer/tev1 examples/decide.py (payload, SYSTEM)",
            "code_commit": code_commit,
            "dtype": dtype,
            "enable_thinking": False,
            "context_limit_tokens": self.limit,
            "policy": "One request per question, built by the authors' payload(). The answer is restricted to the "
                      "supplied option letters, as in the authors' regex-constrained call; the choice is the most "
                      "likely letter and the probabilities are the softmax over those letters. Requests outside "
                      "2-24 options are refused as unsupported. Nothing is truncated or adapted per benchmark.",
        }

    def render(self, state, question):
        options = [{"label": LABELS[i], "key": key, "description": key if description is None else str(description)}
                   for i, (key, description) in enumerate(question["criteria"].items())]
        record = {"state": state, "question": question.get("instructions", ""), "options": options}
        body = self.payload(record, self.model_id)  # validates and builds the two messages
        text = self.tok.apply_chat_template(body["messages"], tokenize=False, add_generation_prompt=True,
                                            enable_thinking=False)
        return options, text

    def __call__(self, state, questions):
        torch = self.torch
        answers, raw = {}, {}
        for name, question in questions.items():
            if question["type"] != "choice":
                raise Unsupported("declared limit: Tev1 answers choice questions only")
            if not 2 <= len(question["criteria"]) <= len(LABELS):
                raise Unsupported(f"declared limit: 2-{len(LABELS)} options, got {len(question['criteria'])}")
            try:
                options, text = self.render(state, question)
            except ValueError as exc:  # the authors' payload() refused the record
                raise Unsupported("declared limit: " + str(exc)) from exc
            batch = self.tok(text, add_special_tokens=False, return_tensors="pt")
            n = batch["input_ids"].shape[-1]
            if self.limit and n + 1 > self.limit:
                raise Unsupported(f"declared limit: {n} prompt tokens, context is {self.limit}")
            with torch.inference_mode():
                logits = self.model(**batch.to(self.device), use_cache=False).logits[0, -1].float()
            ids = [self.letter_ids[o["label"]] for o in options]
            probs = torch.softmax(logits[ids], dim=-1).cpu().tolist()
            best = max(range(len(options)), key=lambda i: probs[i])
            answers[name] = {"type": "choice", "choice": options[best]["key"],
                             "probabilities": {o["key"]: p for o, p in zip(options, probs)}}
            raw[name] = {"label": options[best]["label"], "prompt_tokens": n,
                         "unconstrained_top_token": self.tok.decode([int(logits.argmax())])}
        return {"model": "Tev1-4B-experimental", "answers": answers,
                "usage": {"input_tokens": sum(r["prompt_tokens"] for r in raw.values())}}, raw

    def runtime(self):
        import transformers
        torch = self.torch
        info = {"torch": torch.__version__, "transformers": transformers.__version__, "device": self.device,
                "python": sys.version.split()[0]}
        if str(self.device).startswith("cuda"):
            info.update(cuda=torch.version.cuda, gpu=torch.cuda.get_device_name())
        return info

    def synchronize(self):
        if str(self.device).startswith("cuda"):
            self.torch.cuda.synchronize()
