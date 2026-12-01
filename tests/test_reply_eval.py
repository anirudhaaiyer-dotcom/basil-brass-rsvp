"""The free built-in reader must never get a reply wrong; at worst it asks the guest to clarify."""
import pytest

from app import interpret as nlp
from scripts.eval_replies import score, summary
from tests import reply_eval_data, reply_holdout_data


@pytest.mark.parametrize("cases", [reply_eval_data.CASES, reply_holdout_data.CASES], ids=["tuning-set", "held-out-set"])
def test_built_in_reader(cases, monkeypatch):
    import scripts.eval_replies as E
    monkeypatch.setattr(E, "CASES", cases)
    rows = score(nlp.rules_interpret)
    n, c = summary(rows)
    wrong = [(r["text"], r["want"], r["got"]) for r in rows if r["verdict"] == "wrong"]
    assert wrong == [], wrong
    assert c["correct"] / n >= 0.95, [r["text"] for r in rows if r["verdict"] != "correct"]
