#!/usr/bin/env bash
# tonalkit.tech (site/) on the real engine. Builds the WASM module as it deploys (--target web,
# wasm-opt'd in CI), checks that exact module against the shared fixture (parity.test.mjs), then
# the site: biome, tsc, bun test, the headless-Chromium e2e on that engine and the docs e2e
# (/docs), and finally the release build in site/dist, which .github/workflows/site.yml deploys.
# Needs bun, Node >= 22, what scripts/build-wasm.sh --check asks for, in CI the pinned wasm-opt,
# and Python with site/e2e/requirements.txt and Playwright's Chromium ($SITE_PYTHON, default
# python3; CHROMIUM_EXECUTABLE picks another Chromium).
# shellcheck source=SCRIPTDIR/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
require "bun not installed" bun --version
require "node not installed" node --version
require "$(scripts/build-wasm.sh --check 2>&1 || true)" scripts/build-wasm.sh --check
require_pinned_wasm_opt
py="${SITE_PYTHON:-python3}"
require "playwright not importable by $py: pip install -r site/e2e/requirements.txt, then python -m playwright install chromium" \
  "$py" -c "import playwright, numpy"

engine="$(mktemp -d)"
trap 'rm -rf "$engine"' EXIT
scripts/build-wasm.sh "$engine" --target web
TONALKIT_WASM_DIR="$engine" node --test crates/tonalkit-wasm/tests/parity.test.mjs

cd site
bun install --frozen-lockfile
bunx biome ci .
bunx tsc --noEmit
bun test
ENGINE_DIR="$engine" "$py" e2e/e2e.py
"$py" e2e/docs_e2e.py
ENGINE_DIR="$engine" bun build.ts
# What deploys is the module just tested, byte for byte.
for f in tonalkit_wasm.js tonalkit_wasm_bg.wasm; do
  cmp "$engine/$f" "dist/engine/$f"
done
