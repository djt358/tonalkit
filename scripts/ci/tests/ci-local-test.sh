#!/usr/bin/env bash
# Tests for scripts/ci-local.sh, the local CI runner. This file is identical in every
# Absurdscale repo, like the runner itself. Each test builds a throwaway git repo that holds
# a copy of the runner, a fixture scripts/ci/jobs.sh and stub jobs, so nothing here depends
# on this repo's real jobs or on the host. The last section checks this repo's own jobs.sh.
#   scripts/ci/tests/ci-local-test.sh
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd "$here/../../.." && pwd)"
driver="$root/scripts/ci-local.sh"

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
export GIT_AUTHOR_NAME=test GIT_AUTHOR_EMAIL=test@example.com
export GIT_COMMITTER_NAME=test GIT_COMMITTER_EMAIL=test@example.com
export GIT_CONFIG_NOSYSTEM=1 HOME="$tmp/home"
mkdir -p "$HOME"
git config --global init.defaultBranch main
git config --global advice.detachedHead false
unset CI CI_LOCAL_REF CI_LOCAL_IN_REF FAIL_JOB SKIP_JOB NOTE_JOB 2>/dev/null || true

pass=0
fail=0
check() { # check DESCRIPTION COMMAND...
  local desc="$1"
  shift
  if "$@"; then
    pass=$((pass + 1))
  else
    fail=$((fail + 1))
    printf 'FAIL %s\n' "$desc" >&2
    # shellcheck disable=SC2001 # prefixes every line
    printf '  exit %s; output:\n%s\n' "${code:-?}" "$(sed 's/^/    | /' <<<"${out:-}")" >&2
  fi
}
has() { grep -qE -- "$1" <<<"$out"; }
lacks() { ! grep -qE -- "$1" <<<"$out"; }
ran() { [[ "$(tr '\n' ' ' <"$trace" 2>/dev/null)" == "$1" ]]; }
is() { [[ "$1" == "$2" ]]; }

# --- fixture --------------------------------------------------------------------------
fixture_jobs() {
  cat <<'EOF'
# shellcheck shell=bash
ci_jobs() {
  cat <<'ROWS'
alpha    any    first job
beta     any    second job
mac-one  macos  needs a Mac
gamma    any    third job
delta    any    no script: ci_run runs it
ROWS
}
ci_run() { # jobs without a script
  echo "$1" >>"${TRACE:-/dev/null}"
  echo "ci_run ran $1"
  [[ "${FAIL_JOB:-}" != "$1" ]] || false
  echo "after the failure point"
}
ci_groups() { echo "pair alpha beta"; }
ci_implies() { echo "beta gamma"; }
ci_jobs_for_path() {
  case "$1" in
    a/*) echo alpha ;;
    b/*) echo beta ;;
    m/*) echo mac-one ;;
    both/*) echo alpha; echo gamma ;;
  esac
}
EOF
}

stub_job() { # stub_job DIR NAME
  cat >"$1/scripts/ci/$2.sh" <<STUB
#!/usr/bin/env bash
echo "$2" >>"\${TRACE:-/dev/null}"
echo "output of $2"
echo "cwd \$PWD"
[[ "\${FAIL_JOB:-}" == $2 ]] && { echo "boom in $2"; exit 3; }
[[ "\${NOTE_JOB:-}" == $2 ]] && echo "note: 7 tests"
[[ "\${SKIP_JOB:-}" == $2 ]] && echo "skip: no tool for $2"
exit 0
STUB
  chmod +x "$1/scripts/ci/$2.sh"
}

new_repo() { # new_repo DIR: a repo with the runner, the fixture jobs and an origin/main
  local dir="$1" job
  mkdir -p "$dir/scripts/ci" "$dir/a" "$dir/b" "$dir/m" "$dir/both" "$dir/docs"
  cp "$driver" "$dir/scripts/ci-local.sh"
  fixture_jobs >"$dir/scripts/ci/jobs.sh"
  for job in alpha beta mac-one gamma; do stub_job "$dir" "$job"; done
  echo ".build/" >"$dir/.gitignore"
  for f in a/x b/x m/x both/x docs/x; do echo 1 >"$dir/$f"; done
  git -C "$dir" init -q
  git -C "$dir" add -A
  git -C "$dir" commit -qm init
  git init -q --bare "$dir.origin.git"
  git -C "$dir" remote add origin "$dir.origin.git"
  git -C "$dir" push -q origin main
  git -C "$dir" fetch -q origin
}

repo="$tmp/repo"
new_repo "$repo"
trace="$tmp/trace"

run() { # run ARGS...: the runner in $repo on Linux; sets out, code; trace lists jobs run
  : >"$trace"
  out="$(cd "$repo" && TRACE="$trace" CI_LOCAL_OS="${OS_UNDER_TEST:-Linux}" scripts/ci-local.sh ${1+"$@"} 2>&1)" && code=0 || code=$?
}

# --- help, list, usage errors -------------------------------------------------------------
for arg in help -h --help; do
  run "$arg"
  check "$arg exits 0" is "$code" 0
  check "$arg prints usage" has '^usage: scripts/ci-local.sh'
  check "$arg lists the jobs" has '^  alpha +any +first job$'
  check "$arg runs nothing" ran ""
done

run list
check "list exits 0" is "$code" 0
check "list shows each job, host and description" has '^mac-one +macos +needs a Mac$'
check "list shows the jobs in order" is "$(grep -E '^(alpha|beta|mac-one|gamma|delta) ' <<<"$out" | cut -d' ' -f1 | tr '\n' ' ')" "alpha beta mac-one gamma delta "
check "list shows groups" has '^pair +alpha beta$'
check "list runs nothing" ran ""

run list extra
check "list with arguments exits 2" is "$code" 2

run bogus
check "unknown job exits 2" is "$code" 2
check "unknown job names it" has "unknown job or group: bogus"
check "unknown job prints usage" has '^usage: '
check "unknown job runs nothing" ran ""

run --bogus
check "unknown option exits 2" is "$code" 2
check "unknown option names it" has "unknown option: --bogus"

# --- selection and order ----------------------------------------------------------------
run
check "no arguments exits 0" is "$code" 0
check "no arguments runs every job in order (macOS job skipped)" ran "alpha beta gamma delta "

run all
check "all runs every job" ran "alpha beta gamma delta "

run gamma alpha
check "named jobs run in jobs.sh order" ran "alpha gamma "

run alpha alpha
check "a job named twice runs once" ran "alpha "

run pair
check "a group runs its jobs and what they imply" ran "alpha beta gamma "

run beta
check "a job runs the jobs it implies" ran "beta gamma "

run delta
check "a job without a script runs through ci_run" ran "delta "
check "a ci_run job passes" has '^delta +PASS'
FAIL_JOB="delta" run delta
check "a failing ci_run job fails" is "$code" 1
check "ci_run stops at the first failing command (errexit)" lacks 'after the failure point'


# --- results, output and exit codes ------------------------------------------------------------
run alpha
check "a passing job prints one line" has '^alpha +PASS +[0-9]+s$'
check "a passing job's output stays in its log" lacks '^output of alpha$'
check "the log holds the output" grep -q '^output of alpha$' "$repo/.build/ci-local/alpha.log"

FAIL_JOB=beta run all
check "a failing job exits 1" is "$code" 1
check "jobs after a failure still run" ran "alpha beta gamma delta "
check "the failing job is marked" has '^beta +FAIL +[0-9]+s'
check "the failure prints its log tail" has '^    boom in beta$'
check "the failure names its log" has 'log: \.build/ci-local/beta\.log'
check "the summary marks the failure" has '^  beta +FAIL'

FAIL_JOB=alpha run --fail-fast all
check "--fail-fast exits 1" is "$code" 1
check "--fail-fast stops at the first failure" ran "alpha "
check "--fail-fast marks the rest not run" has '^  gamma +-- +not run'

SKIP_JOB=alpha run alpha
check "a skip exits 0" is "$code" 0
check "a skip is marked with its reason" has '^alpha +SKIP +[0-9]+s +no tool for alpha$'

SKIP_JOB=alpha run --strict alpha
check "--strict makes a skip exit 1" is "$code" 1
check "--strict marks the skip" has 'SKIP \(strict\)'

run --strict alpha
check "--strict with no skips exits 0" is "$code" 0

NOTE_JOB=alpha run alpha
check "a job's note shows in the summary" has '^alpha +PASS +[0-9]+s +7 tests$'

run -v alpha
check "-v streams job output" has '^output of alpha$'
run --verbose alpha
check "--verbose streams job output" has '^output of alpha$'
out="$(cd "$repo" && CI=true TRACE="$trace" CI_LOCAL_OS=Linux scripts/ci-local.sh alpha 2>&1)"
check "CI=true streams job output" has '^output of alpha$'

mkdir -p "$repo/a/deep"
out="$(cd "$repo/a/deep" && CI_LOCAL_OS=Linux "$repo/scripts/ci-local.sh" alpha 2>&1)" && code=0 || code=$?
check "runs from a subdirectory" is "$code" 0
check "jobs run from the repo root" grep -qx "cwd $(cd "$repo" && pwd -P)" "$repo/.build/ci-local/alpha.log"

# --- macOS-only jobs ----------------------------------------------------------------------
run mac-one
check "a macOS job on Linux exits 0" is "$code" 0
check "a macOS job on Linux is not run" ran ""
check "a macOS job on Linux says why" has '^mac-one +SKIP +[0-9]+s +needs macOS'
run --strict mac-one
check "a macOS job on Linux fails under --strict" is "$code" 1
OS_UNDER_TEST=Darwin run mac-one
check "a macOS job runs on macOS" ran "mac-one "

# --- summary files ------------------------------------------------------------------------
FAIL_JOB=beta run alpha beta
md="$repo/.build/ci-local/summary.md"
check "summary.md exists" test -f "$md"
check "summary.md has a table header" grep -qF '| Job | Result | Time | Notes |' "$md"
check "summary.md has a pass row" grep -qE '^\| alpha \| ✅ pass \| [0-9]+s \|' "$md"
check "summary.md has a fail row" grep -qE '^\| beta \| ❌ fail \| [0-9]+s \|' "$md"
check "summary.md names the commit" grep -qF "$(git -C "$repo" rev-parse --short=12 HEAD)" "$md"
check "summary.md names the command" grep -qF 'scripts/ci-local.sh alpha beta' "$md"
check "summary.md has the failure's log tail" grep -qF 'boom in beta' "$md"
check "status.txt is one short line" bash -c "[[ \$(wc -l <'$repo/.build/ci-local/status.txt') -eq 1 ]]"
check "status.txt marks each job" grep -qE '^alpha ✓ beta ✗ gamma ✓ \(' "$repo/.build/ci-local/status.txt"
run gamma
check "old logs are cleared each run" test ! -e "$repo/.build/ci-local/alpha.log"

# --- --dry-run and --changed --------------------------------------------------------------
run --dry-run all
check "--dry-run exits 0" is "$code" 0
check "--dry-run runs nothing" ran ""
check "--dry-run lists the jobs and why" has '^alpha +\(requested\)$'
check "--dry-run lists implied jobs" has '^gamma +\(requested\)$'
run --dry-run beta
check "--dry-run names what implied a job" has '^gamma +\(after beta\)$'

run --changed
check "--changed with no changes exits 0" is "$code" 0
check "--changed with no changes says so" has '^no jobs selected$'
check "--changed with no changes runs nothing" ran ""

echo 2 >"$repo/a/x"
run --dry-run --changed
check "--changed counts an uncommitted change" has '^alpha +\(a/x\)$'
check "--changed selects only what the change needs" lacks '^(beta|gamma) '
git -C "$repo" checkout -q -- a/x

echo new >"$repo/b/new"
run --dry-run --changed
check "--changed counts an untracked file" has '^beta +\(b/new\)$'
check "--changed adds implied jobs" has '^gamma +\(after beta\)$'
rm "$repo/b/new"

git -C "$repo" checkout -q -b feat/x
echo 2 >"$repo/both/x"
git -C "$repo" commit -qam both
run --dry-run --changed
check "--changed counts a commit since the merge-base" has '^alpha +\(both/x\)$'
check "--changed takes every job a path needs" has '^gamma +\(both/x\)$'
run --changed
check "--changed runs the selected jobs" ran "alpha gamma "

run --dry-run --changed=HEAD
check "--changed=BASE uses BASE" has '^no jobs selected$'

run --dry-run --changed alpha
check "--changed plus a job selects both" has '^alpha +\(requested\)$'

echo 2 >"$repo/docs/x"
git -C "$repo" commit -qam docs
run --dry-run --changed=HEAD~1
check "a path with no rule selects nothing" has '^no jobs selected$'

run --changed=no-such-ref
check "--changed with no merge-base exits 2" is "$code" 2
check "--changed with no merge-base says so" has 'no merge-base with no-such-ref'

git -C "$repo" checkout -q main
git -C "$repo" branch -q -D feat/x

norules="$tmp/norules"
new_repo "$norules"
sed -i.bak '/^ci_jobs_for_path/,$d' "$norules/scripts/ci/jobs.sh" && rm "$norules/scripts/ci/jobs.sh.bak"
git -C "$norules" commit -qam "no rules"
out="$(cd "$norules" && CI_LOCAL_OS=Linux scripts/ci-local.sh --dry-run --changed=HEAD~1 2>&1)" && code=0 || code=$?
check "--changed without path rules selects every job" has '^gamma +\(no path rules in scripts/ci/jobs.sh\)$'

# --- --ref and --report -------------------------------------------------------------------
# A branch on origin whose alpha prints a marker, to prove the run used the branch's files.
git -C "$repo" checkout -q -b feat/ref
sed -i.bak 's/^echo "output of alpha"$/echo "output of alpha on feat\/ref"/' "$repo/scripts/ci/alpha.sh" && rm "$repo/scripts/ci/alpha.sh.bak"
git -C "$repo" commit -qam "ref branch"
git -C "$repo" push -q origin feat/ref
ref_sha="$(git -C "$repo" rev-parse HEAD)"
git -C "$repo" checkout -q main
git -C "$repo" branch -q -D feat/ref

fakebin="$tmp/fakebin"
mkdir -p "$fakebin"
cat >"$fakebin/gh" <<'STUB'
#!/usr/bin/env bash
echo "gh $*" >>"$GH_LOG"
case "$*" in
  *pulls/7*) echo feat/ref ;;
esac
STUB
chmod +x "$fakebin/gh"
ghlog="$tmp/gh.log"
runref() { # runref ARGS...: like run, with the fake gh first on PATH
  : >"$trace"
  : >"$ghlog"
  out="$(cd "$repo" && PATH="$fakebin:$PATH" GH_LOG="$ghlog" TRACE="$trace" CI_LOCAL_OS=Linux \
    XDG_CACHE_HOME="$tmp/cache" scripts/ci-local.sh ${1+"$@"} 2>&1)" && code=0 || code=$?
}

runref -v --ref=feat/ref alpha
check "--ref=BRANCH exits 0" is "$code" 0
check "--ref=BRANCH runs the branch's files" has '^output of alpha on feat/ref$'
check "--ref names what it checks" has "^Checking feat/ref at ${ref_sha:0:12}"
check "--ref copies the summary back" grep -qF "${ref_sha:0:12}" "$repo/.build/ci-local/summary.md"
check "--ref removes its worktree" bash -c "! git -C '$repo' worktree list | grep -q ci-src"
check "--ref removes its lock" test ! -e "$tmp/cache/repo/ci-src.lock"

runref -v --ref=7 alpha
check "--ref=PR asks gh for the PR's branch" grep -q 'pulls/7' "$ghlog"
check "--ref=PR runs the PR's head" has '^output of alpha on feat/ref$'

runref -v 7 alpha
check "a bare PR number means --ref" has '^output of alpha on feat/ref$'

runref -v feat/ref alpha
check "a bare branch name means --ref" has '^output of alpha on feat/ref$'

runref --ref=no/such/branch
check "--ref to a missing branch exits 2" is "$code" 2

mkdir -p "$tmp/cache/repo/ci-src.lock"
runref --ref=feat/ref alpha
check "--ref refuses while another run holds the lock" is "$code" 2
check "--ref says how to clear a stale lock" has 'ci-src\.lock'
rmdir "$tmp/cache/repo/ci-src.lock"

runref --ref=feat/ref --report alpha
check "--report exits with the run's result" is "$code" 0
check "--report sets a status on the ref's commit" grep -q "statuses/$ref_sha" "$ghlog"
check "--report uses the local/<os> context" grep -q 'context=local/linux' "$ghlog"
check "--report sends success for a pass" grep -q 'state=success' "$ghlog"

FAIL_JOB=alpha runref --ref=feat/ref --report alpha
check "--report passes a failure through" is "$code" 1
check "--report sends failure for a fail" grep -q 'state=failure' "$ghlog"

runref --report alpha
check "--report on a clean tree reports HEAD" grep -q "statuses/$(git -C "$repo" rev-parse HEAD)" "$ghlog"

echo dirty >"$repo/a/x"
runref --report alpha
check "--report refuses a dirty working tree" is "$code" 2
check "--report says why it refused" has 'uncommitted changes'
git -C "$repo" checkout -q -- a/x

# --- this repo's jobs.sh ------------------------------------------------------------------
# The fixture proves the runner; these prove the real job table is well formed.
# shellcheck source=SCRIPTDIR/../jobs.sh
source "$root/scripts/ci/jobs.sh"
names="$(ci_jobs | awk 'NF && $1 !~ /^#/ { print $1 }')"
check "jobs.sh lists jobs" test -n "$names"
while read -r name host _; do
  [[ -z "$name" || "$name" == \#* ]] && continue
  check "job $name has a valid name" bash -c "[[ '$name' =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*\$ ]]"
  check "job $name has host any or macos" bash -c "[[ '$host' == any || '$host' == macos ]]"
  if [[ ! -e "$root/scripts/ci/$name.sh" ]] && declare -F ci_run >/dev/null; then
    check "job $name has a script or ci_run" true
  else
    check "job $name has an executable script" test -x "$root/scripts/ci/$name.sh"
  fi
done < <(ci_jobs)
check "job names are unique" is "$(sort <<<"$names" | uniq -d)" ""
if declare -F ci_groups >/dev/null; then
  while read -r group members; do
    [[ -z "$group" ]] && continue
    check "group $group is not also a job" bash -c "! grep -qx '$group' <<<'$names'"
    for m in $members; do check "group $group member $m is a job" grep -qx "$m" <<<"$names"; done
  done < <(ci_groups)
fi
if declare -F ci_implies >/dev/null; then
  while read -r from to; do
    [[ -z "$from" ]] && continue
    check "implies: $from is a job" grep -qx "$from" <<<"$names"
    check "implies: $to is a job" grep -qx "$to" <<<"$names"
  done < <(ci_implies)
fi
check "the runner names no repo-specific job" bash -c "! grep -qE 'jobs_for_path\\(\\) *\\{' '$driver'"

echo "$pass passed, $fail failed"
((fail == 0))
