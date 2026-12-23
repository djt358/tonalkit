#!/usr/bin/env bash
# ci-self: the tests for scripts/ci-local.sh and this repo's jobs (scripts/ci/tests/*-test.sh),
# the absurd-tools drift check, then shellcheck on the runner's own files when it's installed.
# Vendored from absurdscale/absurd-tools: change it there, not here.
set -euo pipefail
cd "$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --show-toplevel)"

for t in scripts/ci/tests/*-test.sh; do
  echo "==> $t"
  "$t"
done

if [[ -f .absurd-tools.lock ]]; then
  echo "==> scripts/absurd-sync.sh --check"
  scripts/absurd-sync.sh --check
fi

if command -v shellcheck >/dev/null 2>&1; then
  echo "==> shellcheck"
  files=(scripts/ci-local.sh scripts/ci/ci-self.sh scripts/ci/jobs.sh scripts/ci/tests/*.sh)
  [[ -f scripts/absurd-sync.sh ]] && files+=(scripts/absurd-sync.sh)
  shellcheck -x -S warning "${files[@]}"
else
  echo "note: shellcheck not installed; runner not linted"
fi
