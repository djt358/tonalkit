#!/usr/bin/env bash
# absurd-sync: vendor shared files and doc blocks from absurdscale/absurd-tools, and check that
# nobody edited them in place. Vendored from absurd-tools itself: change it there, not here.
#
#   scripts/absurd-sync.sh --check        every vendored file and block matches .absurd-tools.lock
#   scripts/absurd-sync.sh --update REF   install absurd-tools at REF (a tag, e.g. v0.1.0)
#
# --check is offline and needs no access to absurd-tools, so ci-self runs it everywhere.
# --update clones $ABSURD_TOOLS_URL (default https://github.com/absurdscale/absurd-tools.git), which
# can also be a local path. Exit codes: 0 ok, 1 drift or failure, 2 usage error.
# Written for bash 3.2 (macOS /bin/bash): no associative arrays, no mapfile.
set -euo pipefail

LOCK_NAME=.absurd-tools.lock
DEFAULT_URL=https://github.com/absurdscale/absurd-tools.git
EDIT_HINT='vendored: edit in absurdscale/absurd-tools, then scripts/absurd-sync.sh --update'

usage() {
  cat <<'EOF'
usage: scripts/absurd-sync.sh --check | --update REF | --help
  --check       fail if a vendored file or block differs from .absurd-tools.lock
  --update REF  install absurdscale/absurd-tools at REF (tag) and rewrite the lock
env: ABSURD_TOOLS_URL  clone source for --update (URL or local path)
EOF
}

die() { # die CODE MESSAGE
  printf 'absurd-sync: %s\n' "$2" >&2
  exit "$1"
}

sha256() { # sha256 [FILE]: hex digest of FILE or stdin
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$@" | awk '{ print $1 }'
  else
    shasum -a 256 "$@" | awk '{ print $1 }'
  fi
}

begin_line() { printf '<!-- absurd-tools:begin %s (%s) -->' "$1" "$EDIT_HINT"; }
end_line() { printf '<!-- absurd-tools:end %s -->' "$1"; }

# block_state NAME FILE: prints "none", "open" (begin without end) or "ok".
block_state() {
  awk -v n="$1" '
    $0 ~ "^<!-- absurd-tools:begin " n "( .*)? -->$" { if (!inb) { found = 1; inb = 1 }; next }
    $0 == "<!-- absurd-tools:end " n " -->" { if (inb) { inb = 0; closed = 1 } }
    END { print (!found ? "none" : (inb || !closed) ? "open" : "ok") }
  ' "$2"
}

# block_body NAME FILE: the lines between the markers of the first NAME block.
block_body() {
  awk -v n="$1" '
    $0 ~ "^<!-- absurd-tools:begin " n "( .*)? -->$" { if (!done) inb = 1; next }
    $0 == "<!-- absurd-tools:end " n " -->" { if (inb) { inb = 0; done = 1 }; next }
    inb { print }
  ' "$2"
}

# block_fill NAME FILE SRC: replace the body of NAME in FILE with SRC; canonical begin line.
block_fill() {
  local out="$2.absurd-sync.$$"
  awk -v n="$1" -v src="$3" -v begin="$(begin_line "$1")" '
    $0 ~ "^<!-- absurd-tools:begin " n "( .*)? -->$" && !done {
      print begin
      while ((getline line < src) > 0) print line
      close(src)
      inb = 1
      next
    }
    $0 == "<!-- absurd-tools:end " n " -->" && inb { inb = 0; done = 1; print; next }
    inb { next }
    { print }
  ' "$2" >"$out"
  cat "$out" >"$2"
  rm -f "$out"
}

# block_append NAME FILE SRC: add a NAME block at the end of FILE.
block_append() {
  {
    [[ -s "$2" ]] && printf '\n'
    begin_line "$1"
    printf '\n'
    cat "$3"
    end_line "$1"
    printf '\n'
  } >>"$2"
}

repo_root() {
  git rev-parse --show-toplevel 2>/dev/null || die 1 "not inside a git repository"
}

safe_dest() { # safe_dest PATH: relative and without ..
  case "$1" in
    /* | .. | ../* | */.. | */../*) return 1 ;;
  esac
  return 0
}

cmd_check() {
  local root lock version="" bad=0 nfile=0 nblock=0 kind a b c actual state
  root="$(repo_root)"
  lock="$root/$LOCK_NAME"
  [[ -f "$lock" ]] || die 1 "no $LOCK_NAME in $root; install with scripts/absurd-sync.sh --update REF"
  while read -r kind a b c; do
    case "$kind" in
      version) version="$a" ;;
      file)
        nfile=$((nfile + 1))
        if [[ ! -f "$root/$a" ]]; then
          printf 'absurd-sync: missing %s\n' "$a" >&2
          bad=1
        elif [[ "$(sha256 "$root/$a")" != "$b" ]]; then
          printf 'absurd-sync: edited %s\n' "$a" >&2
          bad=1
        fi
        ;;
      block)
        nblock=$((nblock + 1))
        if [[ ! -f "$root/$b" ]]; then
          printf 'absurd-sync: missing block %s: %s is gone\n' "$a" "$b" >&2
          bad=1
          continue
        fi
        state="$(block_state "$a" "$root/$b")"
        if [[ "$state" == none ]]; then
          printf 'absurd-sync: missing block %s in %s\n' "$a" "$b" >&2
          bad=1
        elif [[ "$state" == open ]]; then
          printf 'absurd-sync: block %s in %s has no end marker\n' "$a" "$b" >&2
          bad=1
        else
          actual="$(block_body "$a" "$root/$b" | sha256)"
          if [[ "$actual" != "$c" ]]; then
            printf 'absurd-sync: edited block %s in %s\n' "$a" "$b" >&2
            bad=1
          fi
        fi
        ;;
    esac
  done <"$lock"
  if ((bad)); then
    printf 'absurd-sync: these are vendored from absurd-tools %s. Change them in absurdscale/absurd-tools,\n' "$version" >&2
    printf '  release a tag, then run scripts/absurd-sync.sh --update TAG here.\n' >&2
    exit 1
  fi
  printf 'absurd-sync: %d files and %d blocks match absurd-tools %s\n' "$nfile" "$nblock" "$version"
}

cmd_update() {
  local ref="$1" root lock url work src manifest commit kind a b rest
  local targets t state f old newlock tmpf
  root="$(repo_root)"
  lock="$root/$LOCK_NAME"
  url="${ABSURD_TOOLS_URL:-$DEFAULT_URL}"
  [[ -d "$url" ]] && url="file://$(cd "$url" && pwd)"
  work="$(mktemp -d)"
  # shellcheck disable=SC2064 # expand now: $work is local
  trap "rm -rf '$work'" EXIT
  src="$work/src"
  if ! git clone -q --depth 1 --branch "$ref" -- "$url" "$src" >"$work/clone.log" 2>&1; then
    cat "$work/clone.log" >&2
    die 1 "can't fetch absurd-tools at $ref from $url"
  fi
  commit="$(git -C "$src" rev-parse HEAD)"
  manifest="$src/manifest.txt"
  [[ -f "$manifest" ]] || die 1 "absurd-tools $ref has no manifest.txt"

  # Plan and validate everything before writing anything.
  : >"$work/files"
  : >"$work/blocks"
  while read -r kind a b rest; do
    [[ -z "$kind" || "$kind" == \#* ]] && continue
    case "$kind" in
      file)
        safe_dest "$b" || die 1 "manifest destination $b leaves the repo"
        [[ -f "$src/$a" ]] || die 1 "manifest source $a is missing in $ref"
        printf '%s %s\n' "$a" "$b" >>"$work/files"
        ;;
      block)
        [[ "$a" =~ ^[a-z0-9-]+$ ]] || die 1 "bad block name $a"
        [[ -f "$src/$b" ]] || die 1 "manifest source $b is missing in $ref"
        targets="$(cd "$root" && git grep -l -E "^<!-- absurd-tools:begin $a( .*)? -->$" 2>/dev/null || true)"
        if [[ -f "$lock" ]]; then
          old="$(awk -v n="$a" '$1 == "block" && $2 == n { print $3 }' "$lock")"
          targets="$(printf '%s\n%s\n' "$targets" "$old" | awk 'NF' | sort -u)"
        fi
        for t in $targets; do
          [[ -f "$root/$t" ]] || continue
          state="$(block_state "$a" "$root/$t")"
          [[ "$state" == open ]] && die 1 "block $a in $t has no end marker; fix it, then rerun"
          [[ "$state" == ok ]] && printf '%s %s %s\n' "$a" "$b" "$t" >>"$work/blocks"
        done
        if ! awk -v n="$a" '$1 == n { f = 1 } END { exit !f }' "$work/blocks"; then
          printf '%s %s %s\n' "$a" "$b" "-" >>"$work/blocks"
        fi
        ;;
      *) die 1 "manifest line kind $kind is not file or block" ;;
    esac
  done <"$manifest"

  # Remove files an earlier release vendored and this one doesn't.
  if [[ -f "$lock" ]]; then
    awk '$1 == "file" { print $2 }' "$lock" | while read -r f; do
      if ! awk -v d="$f" '$2 == d { found = 1 } END { exit !found }' "$work/files"; then
        safe_dest "$f" && rm -f "$root/$f"
      fi
    done
  fi

  newlock="$work/lock"
  {
    printf '# Written by scripts/absurd-sync.sh --update. Do not edit; see absurdscale/absurd-tools.\n'
    printf 'version %s\n' "$ref"
    printf 'commit %s\n' "$commit"
  } >"$newlock"

  while read -r a b; do
    mkdir -p "$(dirname "$root/$b")"
    # Copy beside the target, then rename over it: this script may be one of the files, and
    # bash keeps reading a running script from its open inode, so it must not change in place.
    tmpf="$root/$b.absurd-sync.$$"
    cp "$src/$a" "$tmpf"
    if [[ -x "$src/$a" ]]; then chmod 755 "$tmpf"; else chmod 644 "$tmpf"; fi
    mv -f "$tmpf" "$root/$b"
    printf 'file %s %s\n' "$b" "$(sha256 "$root/$b")" >>"$newlock"
  done <"$work/files"

  while read -r a b t; do
    if [[ "$t" == - ]]; then
      t=AGENTS.md
      [[ -f "$root/$t" ]] || printf '# AGENTS.md\n' >"$root/$t"
      block_append "$a" "$root/$t" "$src/$b"
    else
      block_fill "$a" "$root/$t" "$src/$b"
    fi
    printf 'block %s %s %s\n' "$a" "$t" "$(block_body "$a" "$root/$t" | sha256)" >>"$newlock"
  done <"$work/blocks"

  cp "$newlock" "$lock"
  printf 'absurd-sync: installed absurd-tools %s (%s): %d files, %d blocks\n' \
    "$ref" "${commit:0:12}" "$(grep -c '^file ' "$lock")" "$(grep -c '^block ' "$lock" || true)"
}

case "${1:-}" in
  --check)
    [[ $# -eq 1 ]] || { usage >&2; exit 2; }
    cmd_check
    ;;
  --update)
    [[ $# -eq 2 && -n "$2" ]] || { usage >&2; exit 2; }
    cmd_update "$2"
    ;;
  --update=*)
    [[ $# -eq 1 && -n "${1#--update=}" ]] || { usage >&2; exit 2; }
    cmd_update "${1#--update=}"
    ;;
  -h | --help) usage ;;
  "") usage >&2; exit 2 ;;
  *)
    printf 'absurd-sync: unknown argument %s\n' "$1" >&2
    usage >&2
    exit 2
    ;;
esac
