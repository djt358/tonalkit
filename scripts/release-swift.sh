#!/usr/bin/env bash
# Cuts a Swift package release of tonalkit, so an app can depend on it by URL instead of a local
# path (Bendy's Xcode project, and builders that can't see a Mac's checkout):
#
#   1. scripts/build-xcframework.sh (device + Apple-silicon simulator, generated bindings).
#   2. build/Tonalkit.xcframework.zip and its SHA-256 (what SwiftPM calls the checksum).
#   3. A branch release/vVERSION with one commit: the root Package.swift (binary target by URL and
#      checksum, rendered by scripts/release-swift-lib.sh) and the generated Swift bindings,
#      force-added because they are git-ignored on main. Then the annotated tag vVERSION on it.
#   4. With --publish: pushes the branch and the tag, creates the GitHub release with the zip, and
#      checks that the uploaded asset has the checksum the tag names.
#
# macOS with Xcode only; --publish also needs gh, signed in. Without --publish nothing leaves
# the machine and the script prints the commands that would.
#
# Usage: scripts/release-swift.sh VERSION [--publish]      e.g. scripts/release-swift.sh 0.1.0
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck source=SCRIPTDIR/release-swift-lib.sh
source scripts/release-swift-lib.sh

step() { printf '\n==> %s\n' "$*"; }
fail() { printf '\nrelease-swift: %s\n' "$*" >&2; exit 1; }

[[ $# -ge 1 ]] || fail "usage: scripts/release-swift.sh VERSION [--publish]   e.g. scripts/release-swift.sh 0.1.0"
version=$1
publish=no
[[ "${2:-}" == --publish ]] && publish=yes
[[ $# -le 2 && ( $# -lt 2 || $publish == yes ) ]] || fail "usage: scripts/release-swift.sh VERSION [--publish]"
release_valid_version "$version" || fail "version '$version' is not 1.2.3 (no leading v)"
tag=v$version
branch=release/$tag
zip=build/Tonalkit.xcframework.zip
bindings=swift/TonalkitSmoke/Sources/Tonalkit/Generated

step "checking the checkout"
[ "$(uname -s)" = Darwin ] || fail "needs macOS and Xcode (scripts/build-xcframework.sh)"
[[ -z "$(git status --porcelain)" ]] || fail "the working tree has changes; commit or stash them first"
git rev-parse -q --verify "refs/tags/$tag" >/dev/null && fail "tag $tag already exists locally"
git rev-parse -q --verify "refs/heads/$branch" >/dev/null && fail "branch $branch already exists locally"
if git ls-remote --exit-code --tags origin "$tag" >/dev/null 2>&1; then
    fail "tag $tag already exists on origin"
fi
if [[ $publish == yes ]]; then
    command -v gh >/dev/null || fail "--publish needs gh (brew install gh; gh auth login)"
fi
base=$(git rev-parse HEAD)
echo "    releasing $tag from $(git rev-parse --short HEAD) ($(git rev-parse --abbrev-ref HEAD))"

step "building the XCFramework"
scripts/build-xcframework.sh

step "zipping and checksumming"
rm -f "$zip"
(cd build && ditto -c -k --sequesterRsrc --keepParent Tonalkit.xcframework Tonalkit.xcframework.zip)
checksum=$(shasum -a 256 "$zip" | cut -d ' ' -f 1)
release_valid_checksum "$checksum" || fail "unexpected checksum '$checksum'"
echo "    $zip  $(wc -c <"$zip" | tr -d ' ') bytes"
echo "    checksum $checksum"

step "committing the release on $branch"
git switch -c "$branch"
release_render_package "$version" "$checksum" >Package.swift
swift package dump-package >/dev/null || fail "SwiftPM can't read the rendered Package.swift"
git add Package.swift
git add -f "$bindings"
git commit -q -m "release: Swift package $tag

Root Package.swift with the XCFramework as a binary target by URL
(release asset) and checksum, and the UniFFI Swift bindings generated
from the same build. Base: $base."
git tag -a "$tag" -m "tonalkit $tag (Swift package)"
git log --oneline -1

asset=$(release_asset_url "$version")
publish_cmds=(
    "git push origin $branch $tag"
    "gh release create $tag $zip --repo $release_repo --title 'tonalkit $tag' --notes 'Swift package: add https://github.com/$release_repo at $tag, product Tonalkit. XCFramework checksum $checksum. Built from $base.'"
)
if [[ $publish == no ]]; then
    step "not published (no --publish). To publish:"
    printf '    %s\n' "${publish_cmds[@]}"
    echo "    then check: curl -sL $asset | shasum -a 256   # must print $checksum"
    echo "    To undo instead: git switch - && git branch -D $branch && git tag -d $tag"
    exit 0
fi

step "publishing"
git push origin "$branch" "$tag"
gh release create "$tag" "$zip" --repo "$release_repo" --title "tonalkit $tag" \
    --notes "Swift package: add https://github.com/$release_repo at $tag, product Tonalkit. XCFramework checksum $checksum. Built from $base."

step "checking the uploaded asset"
got=$(curl -fsSL "$asset" | shasum -a 256 | cut -d ' ' -f 1)
[[ "$got" == "$checksum" ]] || fail "the uploaded asset's checksum is $got, the tag names $checksum"
echo "    OK: $asset matches"

step "done"
echo "    In Xcode: File > Add Package Dependencies > https://github.com/$release_repo"
echo "    Dependency rule: Exact Version $version. Product: Tonalkit."
