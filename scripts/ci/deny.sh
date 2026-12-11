#!/usr/bin/env bash
# cargo-deny: licenses, advisories, bans, sources (deny.toml).
# shellcheck source=SCRIPTDIR/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
require "cargo-deny not installed: cargo install --locked cargo-deny" cargo deny --version
cargo deny check
