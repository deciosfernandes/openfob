"""Mutation score of the last ``mutmut run``, and the gate on it (mutmut has no threshold of its own).

Run from ``backend/`` after ``mutmut run`` and ``mutmut export-cicd-stats``:

    python tests/mutation_score.py [--fail-under 95]

Exit code 1 when the score is under the threshold, 2 when there is nothing to score.
"""

import argparse
import json
import sys
from pathlib import Path

# measured 96.7 % on 01/01/2027 (1378 mutants, 45 survivors that change nothing observable)
FAIL_UNDER = 95.0
STATS = Path("mutants/mutmut-cicd-stats.json")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fail-under", type=float, default=FAIL_UNDER, help="minimum score in percent")
    parser.add_argument("--stats", type=Path, default=STATS, help="file written by `mutmut export-cicd-stats`")
    args = parser.parse_args()
    if not args.stats.is_file():
        print(f"{args.stats} not found: run `mutmut run` and `mutmut export-cicd-stats` first", file=sys.stderr)
        return 2
    stats = json.loads(args.stats.read_text(encoding="utf-8"))
    scored = stats["total"] - stats.get("skipped", 0)
    if scored <= 0:
        print("no mutants were tested", file=sys.stderr)
        return 2
    detected = stats["killed"] + stats.get("timeout", 0)  # a mutant that hangs the tests was noticed too
    score = 100 * detected / scored
    survived, untested = stats.get("survived", 0), stats.get("no_tests", 0)
    print(
        f"mutation score {score:.2f} % ({detected} of {scored} mutants detected, {survived} survived, "
        f"{untested} without tests), threshold {args.fail_under:g} %"
    )
    return 0 if score >= args.fail_under else 1


if __name__ == "__main__":
    sys.exit(main())
