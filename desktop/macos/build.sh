#!/bin/sh
# Builds H-UI.app with swiftc. No Xcode project. Run on the Mac.
#   desktop/macos/build.sh           build build/H-UI.app (ad-hoc signed only)
#   desktop/macos/build.sh --test    compile and run the logic self-test only
#   SNAPSHOTS=1 desktop/macos/build.sh   development build with the screenshot hook
set -eu

here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
shared="$root/desktop/shared/Sources"
build="${BUILD_DIR:-$here/build}"
arch=$(uname -m)
target="$arch-apple-macos13.0"
swiftc="xcrun --sdk macosx swiftc"
flags="-swift-version 5 -target $target"
# SNAPSHOTS=1 adds a development hook that captures the app's own views. Never for a release.
[ "${SNAPSHOTS:-}" = 1 ] && flags="$flags -D SNAPSHOTS"

if [ "${1:-}" = "--test" ]; then
    rm -rf "$build/selftest-src"
    mkdir -p "$build/selftest-src"
    cp "$here/Tests/selftest.swift" "$build/selftest-src/main.swift"
    $swiftc $flags -o "$build/selftest" "$shared"/*.swift "$build/selftest-src/main.swift"
    "$build/selftest"
    exit 0
fi

app="$build/H-UI.app"
rm -rf "$app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources/web"

$swiftc $flags -O -o "$app/Contents/MacOS/H-UI" "$shared"/*.swift "$here"/Sources/*.swift

cp "$here/Resources/Info.plist" "$app/Contents/Info.plist"
revision=$(git -C "$root" rev-parse --short HEAD 2>/dev/null || echo unknown)
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion $revision" "$app/Contents/Info.plist"

# The web front end, exactly as the Python gateway serves it.
for name in index.html app.js app.css; do
    cp "$root/h_ui/surfaces/web/static/$name" "$app/Contents/Resources/web/$name"
done

# Notices shown by About and the Help menu.
cp "$root/NOTICE" "$root/LICENSE" "$root/docs/THIRD-PARTY.md" "$app/Contents/Resources/"

# Dock icon from the pill logo.
icons="$build/AppIcon.iconset"
rm -rf "$icons"
$swiftc $flags -o "$build/make_icon" "$here/tools/make_icon.swift"
"$build/make_icon" "$here/Resources/pill-logo.svg" "$icons"
iconutil -c icns "$icons" -o "$app/Contents/Resources/AppIcon.icns"

# Ad-hoc signature only: arm64 refuses unsigned code. No identity, no notarisation.
codesign --force --sign - "$app"
codesign --verify --strict "$app"
echo "$app"
