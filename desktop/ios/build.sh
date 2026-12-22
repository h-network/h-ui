#!/bin/sh
# Compiles the iPad/iPhone app from the shared sources. Run on the Mac.
#   desktop/ios/build.sh            simulator build (build/H-UI.app, ad-hoc signed)
#   SNAPSHOTS=1 desktop/ios/build.sh  simulator build with the screenshot driver
#   DEVICE=1 desktop/ios/build.sh   device build (arm64, unsigned: for compile checks only)
# No Xcode project. Signing for a device and the App Store waits for confirmation.
set -eu

here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
shared="$root/desktop/shared/Sources"
shared_files=$(find "$shared" -name '*.swift' | sort)
build="${BUILD_DIR:-$here/build}"

flags="-swift-version 5"
# SNAPSHOTS=1 adds a development hook that drives the UI for screenshots. Never for a release.
[ "${SNAPSHOTS:-}" = 1 ] && flags="$flags -D SNAPSHOTS"

if [ "${DEVICE:-}" = 1 ]; then
    sdk=iphoneos
    target=arm64-apple-ios18.0
else
    sdk=iphonesimulator
    target="$(uname -m)-apple-ios18.0-simulator"
fi

app="$build/$sdk/H-UI.app"
rm -rf "$app"
mkdir -p "$app"
# The simulator needs the Keychain entitlement in the binary, as Xcode embeds it for simulator builds.
link=""
if [ "$sdk" = iphonesimulator ]; then
    link="-Xlinker -sectcreate -Xlinker __TEXT -Xlinker __entitlements -Xlinker $here/Resources/Simulator.entitlements"
fi
xcrun --sdk "$sdk" swiftc $flags -target "$target" -O -parse-as-library $link \
    -o "$app/H-UI" $shared_files "$here"/Sources/*.swift
cp "$here/Resources/Info.plist" "$app/Info.plist"
revision=$(git -C "$root" rev-parse --short HEAD 2>/dev/null || echo unknown)
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion $revision" "$app/Info.plist"
cp "$root/NOTICE" "$root/LICENSE" "$root/docs/THIRD-PARTY.md" "$app/"
[ "$sdk" = iphonesimulator ] && codesign --force --sign - "$app"
echo "$app"
