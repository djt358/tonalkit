#!/usr/bin/env bash
# The Python module (crates/tonalkit-py): Python gives the CLI's numbers on the shared fixture.
# shellcheck source=SCRIPTDIR/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
require "uv not installed (https://docs.astral.sh/uv/)" uv --version
cd harness
uv sync --locked
uv run pytest ../crates/tonalkit-py/tests
