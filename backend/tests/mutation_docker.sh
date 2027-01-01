#!/usr/bin/env bash
# Mutation tests of the backend in a throw-away Linux container: the way to run them on Windows, where mutmut
# (which needs fork) does not run. From the repository root:
#
#   docker run --rm -v "<absolute path of the repository>/backend:/src:ro" python:3.12 bash /src/tests/mutation_docker.sh
#
# The sources are mounted read-only and copied inside the container, so nothing is written to the working tree.
# Prints the surviving mutants with their diffs, then the score; exit code 1 under the threshold
# (tests/mutation_score.py; extra arguments, e.g. `--fail-under 90`, are passed to it).
set -euo pipefail
export TZ=UTC  # as on the CI runners: some mutants only differ from the Azores clock on a host in another zone
mkdir -p /work
cd /src
tar cf - --exclude=./.venv --exclude=./mutants --exclude=./data --exclude=__pycache__ . | tar xf - -C /work
cd /work
pip install -q --root-user-action=ignore --disable-pip-version-check -c requirements.lock -e '.[dev,mutation]'
mutmut run 2>&1 | tr '\r' '\n' | grep -v '^[[:space:]]*$' | tail -n 2
mutmut export-cicd-stats > /dev/null
mutmut results | awk -F: '/: survived/ { gsub(/ /, "", $1); print $1 }' | while read -r mutant; do
    echo "== $mutant"
    mutmut show "$mutant" | grep -E '^[-+]' | grep -v -E '^(---|\+\+\+) ' || true
done
python tests/mutation_score.py "$@"
