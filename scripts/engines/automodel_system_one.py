"""Decision Index engine for open decision models whose model card documents

    model = AutoModel.from_pretrained(repo, trust_remote_code=True, dtype=...).to("cuda")
    model.system_one(state, questions)

(LiquidAI d1, vLLM-SR d3, BIGAI GS1, Valen-Decision, ...). Same thin wrapper as liquid_d1.py: the author's own call,
no prompt of our own, no truncation, no option filtering, default settings, weights pinned to one revision.

    PYTHONPATH=<kit>:scripts/engines python -m decision_index run --rows rows.jsonl.gz \
        --engine automodel_system_one:AutoModelSystemOne --option model=<repo> --option revision=<commit> --out <dir>
"""
from liquid_d1 import LiquidD1Engine


class AutoModelSystemOne(LiquidD1Engine):
    name = "automodel-system-one"
