#!/usr/bin/env bash
# ci-local.sh: run this repo's CI jobs on your machine, the same way in every Absurdscale repo.
# This file is shared byte-for-byte across the repos; the jobs live in scripts/ci/jobs.sh and
# scripts/ci/<job>.sh (or jobs.sh's ci_run JOB, for a job with no script). Change it in every repo or in none, with scripts/ci/tests/ci-local-test.sh.
# Works with macOS's bash 3.2: no associative arrays, no empty-array expansions under set -u.
set -euo pipefail

usage() {
  cat <<'EOF'
usage: scripts/ci-local.sh [OPTIONS] [JOB|GROUP...]
       scripts/ci-local.sh list | help

  (no JOB)          every job, in order (same as all)
  all               every job
  JOB, GROUP        only these (and the jobs they imply); see list
  list              the jobs: name, host (any or macos), what each checks
  help, -h          this text

  --changed[=BASE]  the jobs your changes need since the merge-base with BASE
                    (default origin/main), counting uncommitted and untracked files
  --dry-run         print the selected jobs and why; run nothing
  --strict          a SKIP counts as a failure (use before merging, on the Mac)
  --fail-fast       stop at the first failing job
  -v, --verbose     stream job output (default: one line per job; the log tail on failure)
  --ref=PR|BRANCH   check a PR's head or a branch's tip in a throwaway worktree
                    (a bare PR number or branch works too: scripts/ci-local.sh 36)
  --report          set a local/<os> commit status with the result (needs gh)

Exit: 0 every job passed or skipped, 1 a job failed (or skipped under --strict), 2 usage.
Logs: .build/ci-local/<job>.log; .build/ci-local/summary.md is a table to paste into a PR.
EOF
}

die_usage() { # die_usage MESSAGE
  echo "error: $1" >&2
  usage >&2
  exit 2
}

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$(git -C "$here" rev-parse --show-toplevel)"
top="$PWD"
jobs_dir="scripts/ci"
log_dir="${CI_LOCAL_LOG_DIR:-.build/ci-local}"
os="${CI_LOCAL_OS:-$(uname -s)}"

# shellcheck source=SCRIPTDIR/ci/jobs.sh
source "$jobs_dir/jobs.sh"

# The job table, without comments or blank lines: NAME HOST DESCRIPTION.
job_rows="$(ci_jobs | awk 'NF && $1 !~ /^#/')"
job_names="$(awk '{ print $1 }' <<<"$job_rows")"
group_rows=""
if declare -F ci_groups >/dev/null; then group_rows="$(ci_groups | awk 'NF && $1 !~ /^#/')"; fi
implies_rows=""
if declare -F ci_implies >/dev/null; then implies_rows="$(ci_implies | awk 'NF && $1 !~ /^#/')"; fi
name_width="$(awk '{ if (length($1) > w) w = length($1) } END { print w + 2 }' <<<"$job_rows")"

is_job() { grep -qxF -- "$1" <<<"$job_names"; }
job_host() { awk -v j="$1" '$1 == j { print $2 }' <<<"$job_rows"; }
group_members() { awk -v g="$1" '$1 == g { $1 = ""; print }' <<<"$group_rows"; }

print_jobs() { # print_jobs INDENT
  awk -v i="$1" -v w="$name_width" '{ n = $1; h = $2; $1 = ""; $2 = ""; sub(/^ +/, ""); printf "%s%-" w "s%-7s%s\n", i, n, h, $0 }' <<<"$job_rows"
}

list() {
  print_jobs ""
  if [[ -n "$group_rows" ]]; then
    echo
    echo "groups:"
    awk -v w="$name_width" '{ g = $1; $1 = ""; sub(/^ +/, ""); printf "%-" w "s%s\n", g, $0 }' <<<"$group_rows"
  fi
}

# --- arguments ----------------------------------------------------------------------------
changed_base=""
dry_run=0
strict=0
fail_fast=0
verbose=0
[[ "${CI:-}" == true ]] && verbose=1
ref=""
report=0
requested=""
inner_args=""

if (($# > 0)); then
  case "$1" in
    help | -h | --help)
      usage
      echo
      echo "jobs:"
      print_jobs "  "
      exit 0
      ;;
    list)
      (($# == 1)) || die_usage "list takes no arguments"
      list
      exit 0
      ;;
  esac
fi

for arg in "$@"; do
  case "$arg" in
    --ref=*) ref="${arg#--ref=}" ;;
    --report) report=1 ;;
    *)
      case "$arg" in
        --changed) changed_base=origin/main ;;
        --changed=*) changed_base="${arg#--changed=}" ;;
        --dry-run) dry_run=1 ;;
        --strict) strict=1 ;;
        --fail-fast) fail_fast=1 ;;
        -v | --verbose) verbose=1 ;;
        -*) die_usage "unknown option: $arg" ;;
        all) requested="$requested $job_names" ;;
        */*) # A branch: scripts/ci-local.sh feat/x is --ref=feat/x (job names have no slash).
          ref="$arg"
          continue
          ;;
        *[!0-9]*)
          if is_job "$arg"; then
            requested="$requested $arg"
          elif [[ -n "$(group_members "$arg")" ]]; then
            requested="$requested $(group_members "$arg")"
          else
            die_usage "unknown job or group: $arg"
          fi
          ;;
        *) # A bare number is a PR: scripts/ci-local.sh 36 is --ref=36.
          ref="$arg"
          continue
          ;;
      esac
      inner_args="$inner_args $arg"
      ;;
  esac
done

fmt_time() { if (($1 >= 60)); then echo "$(($1 / 60))m $(($1 % 60))s"; else echo "${1}s"; fi; }

repo_slug() {
  git remote get-url origin | sed -E 's#^(git@github\.com:|https://github\.com/|ssh://git@github\.com/)##; s#\.git$##'
}

post_status() { # post_status SHA EXIT_CODE STATUS_FILE
  local state=success context desc
  (($2 == 0)) || state=failure
  context="local/$(tr '[:upper:]' '[:lower:]' <<<"$os")"
  desc="exit $2"
  [[ -s "$3" ]] && desc="$(head -n 1 "$3" | cut -c 1-140)"
  if gh api -X POST "repos/$(repo_slug)/statuses/$1" -f state="$state" -f context="$context" \
    -f description="$desc" >/dev/null; then
    echo "Reported $state as \"$context\" on ${1:0:12}."
  else
    echo "Couldn't set the commit status (see gh's error above; is gh signed in?)." >&2
  fi
}

if ((report)) && ! command -v gh >/dev/null 2>&1; then
  echo "error: --report needs the GitHub CLI (gh)" >&2
  exit 2
fi

# --- --ref: run this script from a worktree of the ref, then report ------------------------
if [[ -n "$ref" ]]; then
  cache="${XDG_CACHE_HOME:-$HOME/.cache}/$(basename "$top")"
  case "$ref" in
    *[!0-9]*) branch="$ref" ;;
    # The PR's branch, as gh reports it: GitHub's pull/N/head ref can lag a fresh push.
    *) branch="$(gh api "repos/$(repo_slug)/pulls/$ref" --jq .head.ref 2>/dev/null || echo "pull/$ref/head")" ;;
  esac
  git fetch -q origin "$branch" 2>/dev/null || {
    echo "error: can't fetch $branch from origin" >&2
    exit 2
  }
  sha="$(git rev-parse FETCH_HEAD)"
  mkdir -p "$cache"
  lock="$cache/ci-src.lock"
  mkdir "$lock" 2>/dev/null || {
    echo "error: another --ref run is using $cache/ci-src. If none is, remove $lock" >&2
    exit 2
  }
  worktree="$cache/ci-src"
  # shellcheck disable=SC2329 # run by the EXIT trap
  cleanup_ref() {
    git -C "$top" worktree remove --force "$worktree" >/dev/null 2>&1 || true
    rmdir "$lock" 2>/dev/null || true
  }
  trap cleanup_ref EXIT
  # Left behind by a run that was killed.
  git worktree remove --force "$worktree" >/dev/null 2>&1 || true
  rm -rf "$worktree"
  git worktree prune
  git worktree add -q --detach "$worktree" "$sha" || exit 2
  echo "Checking $ref at ${sha:0:12} (in $worktree)"
  code=0
  # shellcheck disable=SC2086 # inner_args is a word list of options and job names
  CI_LOCAL_REF="$ref" CI_LOCAL_IN_REF=1 "$worktree/scripts/ci-local.sh" $inner_args || code=$?
  if [[ -d "$worktree/$log_dir" ]]; then
    rm -rf "$log_dir"
    mkdir -p "$log_dir"
    cp -R "$worktree/$log_dir/." "$log_dir/"
    echo "Logs copied to $log_dir/"
  fi
  ((report)) && post_status "$sha" "$code" "$log_dir/status.txt"
  exit "$code"
fi

if ((report)) && [[ -n "$(git status --porcelain)" ]]; then
  echo "error: --report on uncommitted changes would label a commit with untested code; commit or use --ref" >&2
  exit 2
fi

# --- selection: lines of "JOB<TAB>REASON", first reason wins ----------------------------------
selection=""
tab=$'\t'
select_job() { # select_job JOB REASON
  [[ -n "$(reason_of "$1")" ]] || selection="$selection$1$tab$2
"
}
reason_of() { awk -F '\t' -v j="$1" '$1 == j { print $2; exit }' <<<"$selection"; }

for job in $requested; do select_job "$job" requested; done

if [[ -n "$changed_base" ]]; then
  base="$(git merge-base "$changed_base" HEAD 2>/dev/null)" || {
    echo "error: no merge-base with $changed_base" >&2
    exit 2
  }
  while IFS= read -r path; do
    [[ -z "$path" || "$path" == "$log_dir"/* ]] && continue
    if declare -F ci_jobs_for_path >/dev/null; then
      while IFS= read -r job; do
        [[ -n "$job" ]] && select_job "$job" "$path"
      done < <(ci_jobs_for_path "$path")
    else
      for job in $job_names; do select_job "$job" "no path rules in scripts/ci/jobs.sh"; done
    fi
  done < <({
    git diff --name-only "$base"
    git ls-files --others --exclude-standard
  } | sort -u)
elif [[ -z "$requested" ]]; then
  for job in $job_names; do select_job "$job" requested; done
fi

# Implications, until nothing new: selecting FROM also selects TO.
while [[ -n "$implies_rows" ]]; do
  before="$selection"
  while read -r from to; do
    [[ -n "$(reason_of "$from")" ]] && select_job "$to" "after $from"
  done <<<"$implies_rows"
  [[ "$selection" == "$before" ]] && break
done

selected=""
for job in $job_names; do
  [[ -n "$(reason_of "$job")" ]] && selected="$selected $job"
done

if [[ -z "$selected" ]]; then
  echo "no jobs selected"
  exit 0
fi
if ((dry_run)); then
  for job in $selected; do printf "%-${name_width}s(%s)\n" "$job" "$(reason_of "$job")"; done
  exit 0
fi

# --- run --------------------------------------------------------------------------------------
if declare -F ci_preflight >/dev/null; then ci_preflight; fi

# run_job JOB: scripts/ci/JOB.sh, else jobs.sh's ci_run JOB in a fresh bash, where errexit
# holds (inside "cmd || code=$?" it would not).
run_job() {
  if [[ -e "$jobs_dir/$1.sh" ]] || ! declare -F ci_run >/dev/null; then
    "$jobs_dir/$1.sh"
  else
    bash -c 'set -euo pipefail; source "$1"; ci_run "$2"' ci_run "$jobs_dir/jobs.sh" "$1"
  fi
}

mkdir -p "$log_dir"
rm -f "$log_dir"/*.log "$log_dir/summary.md" "$log_dir/status.txt"
export CI_LOCAL=1 CI_LOCAL_LOG_DIR="$log_dir"

lines=""   # terminal summary
rows=""    # summary.md table rows
details="" # summary.md failure tails
status_line=""
failed=0
stopped=0
total_start=$SECONDS

for job in $selected; do
  log="$log_dir/$job.log"
  if ((stopped)); then
    lines="$lines$(printf "  %-${name_width}s--    not run" "$job")
"
    rows="$rows| $job | not run | | |
"
    continue
  fi
  ((verbose)) && echo "==> $job" || printf "%-${name_width}s" "$job"
  start=$SECONDS
  note=""
  if [[ "$(job_host "$job")" == macos && "$os" != Darwin ]]; then
    echo "skip: needs macOS (Xcode); run it on the Mac" >"$log"
    ((verbose)) && cat "$log"
    code=0
  elif ((verbose)); then
    code=0
    run_job "$job" 2>&1 | tee "$log" || code=$?
  else
    code=0
    run_job "$job" >"$log" 2>&1 || code=$?
  fi
  secs=$((SECONDS - start))
  last="$(awk 'NF { l = $0 } END { print l }' "$log")"
  if ((code != 0)); then
    status=FAIL mark="✗" md="❌ fail" note="log: $log"
    failed=1
  elif [[ "$last" == "skip: "* ]]; then
    status=SKIP mark="–" md="⚪ skip" note="${last#skip: }"
    if ((strict)); then
      status="SKIP (strict)" md="❌ skip (strict)"
      failed=1
    fi
  else
    status=PASS mark="✓" md="✅ pass"
    note="$(awk '/^note: / { n = substr($0, 7) } END { print n }' "$log")"
  fi
  line="$(printf '%-4s %4s' "$status" "$(fmt_time "$secs")")"
  [[ -n "$note" ]] && line="$line  $note"
  if ((verbose)); then
    printf "%-${name_width}s%s\n" "$job" "$line"
  else
    echo "$line"
  fi
  if ((code != 0)) && ((!verbose)); then
    tail -n 25 "$log" | sed 's/^/    /'
  fi
  lines="$lines$(printf "  %-${name_width}s%s" "$job" "$line")
"
  rows="$rows| $job | $md | $(fmt_time "$secs") | ${note} |
"
  status_line="$status_line$job $mark "
  if ((code != 0)); then
    details="$details
#### $job

\`\`\`
$(tail -n 40 "$log")
\`\`\`
"
    ((fail_fast)) && stopped=1
  fi
done

total="$(fmt_time $((SECONDS - total_start)))"
sha="$(git rev-parse --short=12 HEAD)"
state=""
[[ -n "$(git status --porcelain)" ]] && state=" (uncommitted changes)"
[[ -n "${CI_LOCAL_REF:-}" ]] && state=" (${CI_LOCAL_REF})"
host="$os"
[[ "$os" == Darwin ]] && host="macOS $(sw_vers -productVersion 2>/dev/null || true)"
cmd="scripts/ci-local.sh${*:+ $*}"

{
  echo "| Job | Result | Time | Notes |"
  echo "|---|---|---|---|"
  printf '%s' "$rows"
  echo
  echo "\`$sha\`$state · $host ($(uname -m)) · $total · \`$cmd\`"
  if [[ -n "$details" ]]; then
    echo
    echo "<details><summary>Failure logs</summary>"
    printf '%s' "$details"
    echo "</details>"
  fi
} >"$log_dir/summary.md"
echo "${status_line}($total)" >"$log_dir/status.txt"

echo
echo "summary:"
printf '%s' "$lines"
echo "For the PR: $log_dir/summary.md"
((report)) && post_status "$(git rev-parse HEAD)" "$failed" "$log_dir/status.txt"
exit "$failed"
