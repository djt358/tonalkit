#!/usr/bin/env bash
# ci-self: the tests for scripts/ci-local.sh and this repo's jobs (scripts/ci/tests/*-test.sh),
# then shellcheck on the runner's own files when it's installed. Shared across Absurdscale repos.
set -euo pipefail
cd "$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --show-toplevel)"

for t in scripts/ci/tests/*-test.sh; do
  echo "==> $t"
  "$t"
done

if command -v shellcheck >/dev/null 2>&1; then
  echo "==> shellcheck"
  shellcheck -x -S warning scripts/ci-local.sh scripts/ci/ci-self.sh scripts/ci/jobs.sh scripts/ci/tests/*.sh
else
  echo "note: shellcheck not installed; runner not linted"
fi
