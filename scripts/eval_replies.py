"""Score reply readers on the realistic reply set.

    .venv/bin/python -m scripts.eval_replies            # built-in (free) reader
    .venv/bin/python -m scripts.eval_replies gemini     # also the free Gemini reader, if GEMINI_API_KEY is set

correct = right decision, party size, dietary labels and opt-out flag
safe    = said "unclear" where the meaning was clear (the guest just gets one clarification email)
wrong   = anything else; the target is zero
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import interpret as nlp  # noqa: E402
from tests.reply_eval_data import CASES  # noqa: E402

CODE = {"ATTENDING": "A", "DECLINED": "D", "UNCLEAR": "U"}


def score(reader):
    rows = []
    for text, want, party, diet, dnc in CASES:
        it, used = nlp.interpret(reader, text)
        decision, got_party = nlp.decide(it)
        got = CODE[decision]
        labels = sorted(d.label for d in it.dietary)
        same = (got == want and it.do_not_contact == dnc and
                (want != "A" or (got_party == party and labels == sorted(diet))))
        if same:
            verdict = "correct"
        elif got == "U" and want != "U" and it.do_not_contact == dnc:
            verdict = "safe"
        else:
            verdict = "wrong"
        rows.append({"text": text, "want": f"{want}{party if want == 'A' else ''}{' +' + ','.join(diet) if diet else ''}{' DNC' if dnc else ''}",
                     "got": f"{got}{got_party if got == 'A' else ''}{' +' + ','.join(labels) if labels else ''}{' DNC' if it.do_not_contact else ''}",
                     "verdict": verdict, "reader": used})
    return rows


def summary(rows):
    n = len(rows)
    c = {v: sum(r["verdict"] == v for r in rows) for v in ("correct", "safe", "wrong")}
    return n, c


def main():
    readers = [("built-in", nlp.rules_interpret)]
    if "gemini" in sys.argv[1:]:
        if not os.environ.get("GEMINI_API_KEY"):
            print("GEMINI_API_KEY is not set; skipping Gemini.")
        else:
            readers.append(("gemini", nlp.GeminiInterpreter()))
    for name, reader in readers:
        rows = score(reader)
        n, c = summary(rows)
        print(f"\n{name}: {n} replies · {c['correct']} correct ({c['correct'] * 100 // n}%) · {c['safe']} safe (clarify) · {c['wrong']} WRONG")
        for r in rows:
            if r["verdict"] != "correct":
                print(f"  {r['verdict']:5}  want {r['want']:<22} got {r['got']:<22} {r['text'][:70]!r}")


if __name__ == "__main__":
    main()
