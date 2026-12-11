#!/usr/bin/env bash
# The Python harness: its tests and the provenance register (uv sync builds tonalkit-py with maturin).
# shellcheck source=SCRIPTDIR/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
require "uv not installed (https://docs.astral.sh/uv/)" uv --version
cd harness
uv sync --locked
uv run pytest
uv run tkh provenance --register ../data-register.csv --packs-root ../packs
