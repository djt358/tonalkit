#!/usr/bin/env bash
# The volunteer recording kit (kit/): node unit tests, then the headless-Chromium end-to-end run.
# Needs Node >= 22 and Python with kit/tests/requirements.txt and Playwright's Chromium;
# CI installs them into the harness env (.github/workflows/ci.yml, job kit).
# shellcheck source=SCRIPTDIR/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
require "node not installed" node --version
py=python3
[[ -x harness/.venv/bin/python ]] && py=harness/.venv/bin/python
require "playwright not importable by $py: uv pip install --python harness/.venv -r kit/tests/requirements.txt, then python -m playwright install chromium" "$py" -c "import playwright, numpy, scipy"
[[ "$py" == python3 ]] || export PATH="$PWD/harness/.venv/bin:$PATH"
exec kit/tests/run.sh
