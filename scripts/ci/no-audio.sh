#!/usr/bin/env bash
# The repository is public: no recordings of people, ever.
# shellcheck source=SCRIPTDIR/lib.sh
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
exec scripts/check-no-audio.sh
