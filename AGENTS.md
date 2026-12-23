# AGENTS.md

Standing instructions for AI agents (Claude, Codex, etc.) in this repo. Everything else, for humans and agents alike, is in [CONTRIBUTING](CONTRIBUTING.md): setup, local CI, code organisation, decisions and data provenance. Read it before you change anything.

<!-- absurd-tools:begin agent-rules (vendored: edit in absurdscale/absurd-tools, then scripts/absurd-sync.sh --update) -->
## Absurdscale rules (every repo)

These hold in every Absurdscale repo and win over anything older in this file or in `CLAUDE.md`. This section is vendored from the private `absurdscale/absurd-tools` repo, so change it there, then run `scripts/absurd-sync.sh --update TAG`. `ci-self` fails if it's edited here.

1. **Humans own all final code output.** DJ reviews and merges every PR, and agents never merge. Commits are authored by the human owner. Never sign a commit with an agent's key, never add `Co-Authored-By` or other agent trailers, and never name a model in a commit, a branch or code. If the environment's git config signs as an agent, commit with `-c commit.gpgsign=false`, or with the owner's key when one is configured.
2. **One AI cosign, as the first line you write in every PR body:** `Human: DJ | AI: Claude {Haiku|Sonnet|Opus|Fable}`. The tier is required; a version or date is optional. Other agents put their own name in the same slot. This line is the only place a model is named. Attribution lines a tool injects may sit above it.
3. **Branches:** `{type}/{what-it-does}`. Never `claude/` or any other tool-generated name.
4. **PR lifecycle.** Open every PR as a draft. While it's a draft, run local CI (`scripts/ci-local.sh --changed`), fix until green, and paste `.build/ci-local/summary.md` into the PR. Mark it **ready for review** as soon as it's ready for a human: local CI green, every GitHub check that runs on it green, automated review (CodeRabbit, CodeQL and the like) answered, and the body says what DJ must still run, such as `scripts/ci-local.sh --strict` on the Mac for jobs that SKIP on Linux. A PR that depends on an unmerged PR stays a draft until its base merges.
5. **Report PR status with one emoji:** ⚪ draft, don't merge yet; 🟡 CI running; 🟠 awaiting automated review; 🔴 blocked; 🟢 ready for DJ's review and merge.
6. **TDD.** Write a failing test, watch it fail, then make it pass. Test requirements are exhaustive: edge cases, failure paths and determinism, not just the happy path.
7. **Say what you didn't verify.** If a check can't run where you are (no macOS, no toolchain), say so in the PR. Never claim a test passed that you didn't run.
<!-- absurd-tools:end agent-rules -->

## This repo

- **It's public.** Never commit recordings of people (`scripts/ci-local.sh no-audio` checks), secrets, or anything from the private Absurdscale repos beyond what `.absurd-tools.lock` vendors.
- **Local CI first:** `scripts/ci-local.sh --changed`, as in [CONTRIBUTING](CONTRIBUTING.md#local-ci-scriptsci-localsh). GitHub Actions also run here, since the repo is public; a PR is ready for review only when they're green too.
