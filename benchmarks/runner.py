"""The 42 pairs of `cases.py`: each COMPUTE against the same one without ROUNDED.

    python -m benchmarks.runner            # about a second
    python -m benchmarks.runner --json benchmarks/results/pairs.json

The inputs are all the ones that the PIC of each field allows. Exits with 1 if an answer is not the
expected one.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from benchmarks.cases import BENCHMARK_CASES
from verify_cbl.audit import without_rounded
from verify_cbl.exact import check_cobol


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", type=Path, help="Where to save the counts.")
    asked = parser.parse_args()
    answers: Counter[str] = Counter()
    proofs: Counter[str] = Counter()
    wrong, seconds = 0, 0.0
    for case in BENCHMARK_CASES:
        cobol = case["cobol"]
        found = check_cobol(cobol, without_rounded(cobol), case["vars"]).verdict
        answers[found.answer.value] += 1
        seconds += found.seconds
        example = ""
        if found.inputs is not None:
            example = ", ".join(f"{k} = {float(v):g}" for k, v in found.inputs.items())
        else:
            proofs[found.how.value] += 1
        expected = "different" if case["expected_drift"] else "equal"
        wrong += found.answer.value != expected
        mark = "" if found.answer.value == expected else f"  expected {expected}"
        print(f"{case['id']:10} {found.answer.value:10} {example}{mark}")
    counts = {
        "pairs": len(BENCHMARK_CASES),
        "answers": dict(answers),
        "equal_by": dict(proofs),
        "not_expected": wrong,
        "seconds": round(seconds, 2),
    }
    print(json.dumps(counts, indent=2))
    if asked.json:
        asked.json.write_text(json.dumps(counts, indent=2) + "\n")
    return int(wrong > 0)


if __name__ == "__main__":
    raise SystemExit(main())
