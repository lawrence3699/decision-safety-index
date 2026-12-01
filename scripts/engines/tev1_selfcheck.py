"""Check that local scoring of Tev1 agrees with free greedy generation on the authors' four example requests.

    PYTHONPATH=<decision-index kit>:<this folder> python tev1_selfcheck.py <model dir> <tev1 repo dir>

For each example it prints the letter the model writes when left free (8 new tokens, thinking disabled) and the
letter the engine picks from the constrained next-token scores. They should match and be a single letter.
"""
import json
import sys
from pathlib import Path

import torch

from tev1 import Tev1Engine

model_dir, repo = sys.argv[1], Path(sys.argv[2])
engine = Tev1Engine(model=model_dir, repo=str(repo))
agree = total = 0
for path in sorted((repo / "examples").glob("*.json")):
    record = json.loads(path.read_text())
    question = {"type": "choice", "instructions": record["question"],
                "criteria": {o["key"]: o["description"] for o in record["options"]}}
    options, text = engine.render(record["state"], question)
    batch = engine.tok(text, add_special_tokens=False, return_tensors="pt").to(engine.device)
    with torch.inference_mode():
        out = engine.model.generate(**batch, max_new_tokens=8, do_sample=False)
    free = engine.tok.decode(out[0, batch["input_ids"].shape[-1]:], skip_special_tokens=True).strip()
    response, raw = engine(record["state"], {"decision": question})
    picked = raw["decision"]["label"]
    total += 1
    agree += free == picked
    print(json.dumps({"example": path.name, "free_generation": free, "engine_label": picked,
                      "engine_choice": response["answers"]["decision"]["choice"],
                      "p": round(max(response["answers"]["decision"]["probabilities"].values()), 4)}), flush=True)
print(f"SELFCHECK {agree}/{total} agree")
sys.exit(0 if agree == total else 2)
