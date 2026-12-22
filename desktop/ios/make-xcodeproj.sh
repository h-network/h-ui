#!/bin/sh
# Generates a minimal Xcode project for signing and installing the iPhone/iPad app on a real device.
# The swiftc builds (desktop/ios/build.sh, desktop/macos/build.sh) stay the way to build for the
# simulator and the Mac; this project exists only because a device needs a provisioning profile.
#
#   DEVELOPMENT_TEAM=XXXXXXXXXX desktop/ios/make-xcodeproj.sh
#
# DEVELOPMENT_TEAM is the 10-character team id (Xcode > Settings > Accounts > the team, or
# `defaults read com.apple.dt.Xcode IDEProvisioningTeamByIdentifier`). BUNDLE_ID defaults to
# nl.h-network.h-ui.dev, which must be unique to the Apple ID being used.
# Output: desktop/ios/build/xcode/H-UI.xcodeproj (not committed).
set -eu

here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
out="$here/build/xcode"
: "${DEVELOPMENT_TEAM:?set DEVELOPMENT_TEAM to your 10-character team id}"
bundle="${BUNDLE_ID:-nl.h-network.h-ui.dev}"

rm -rf "$out"
mkdir -p "$out/Assets.xcassets/AppIcon.appiconset" "$out/Resources"

# Opaque 1024 icon for the asset catalog.
xcrun --sdk macosx swiftc -o "$out/make_icon" "$root/desktop/macos/tools/make_icon.swift"
"$out/make_icon" unused "$out/Assets.xcassets/AppIcon.appiconset" --ios
rm "$out/make_icon"
cat > "$out/Assets.xcassets/Contents.json" <<'EOF'
{ "info" : { "author" : "xcode", "version" : 1 } }
EOF
cat > "$out/Assets.xcassets/AppIcon.appiconset/Contents.json" <<'EOF'
{
  "images" : [ { "filename" : "icon-1024.png", "idiom" : "universal", "platform" : "ios", "size" : "1024x1024" } ],
  "info" : { "author" : "xcode", "version" : 1 }
}
EOF

cp "$root/NOTICE" "$root/LICENSE" "$root/docs/THIRD-PARTY.md" "$out/Resources/"

# Info.plist from the shared one, with the identity left to build settings.
cp "$here/Resources/Info.plist" "$out/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier \$(PRODUCT_BUNDLE_IDENTIFIER)" "$out/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleExecutable \$(EXECUTABLE_NAME)" "$out/Info.plist"
/usr/libexec/PlistBuddy -c "Delete :MinimumOSVersion" "$out/Info.plist" || true

sources=$( (find "$root/desktop/shared/Sources" -name '*.swift'; ls "$here"/Sources/*.swift) | sort)

SOURCES="$sources" OUT="$out" TEAM="$DEVELOPMENT_TEAM" BUNDLE="$bundle" python3 - <<'PY'
import hashlib, os

sources = os.environ["SOURCES"].split("\n")
out, team, bundle = os.environ["OUT"], os.environ["TEAM"], os.environ["BUNDLE"]


def ident(name):
    return hashlib.sha1(name.encode()).hexdigest()[:24].upper()


objects = []
def add(name, body):
    objects.append(f"\t\t{ident(name)} /* {name} */ = {body};")


def q(text):
    return '"' + text.replace('"', '\\"') + '"'


files = [(path, os.path.basename(path)) for path in sources if path]
resources = [(f"{out}/Resources/{n}", n) for n in ("NOTICE", "LICENSE", "THIRD-PARTY.md")]
catalog = (f"{out}/Assets.xcassets", "Assets.xcassets")
plist = (f"{out}/Info.plist", "Info.plist")

build_files, source_refs = [], []
for path, name in files:
    add(f"ref:{path}", f'{{isa = PBXFileReference; lastKnownFileType = sourcecode.swift; name = {q(name)}; path = {q(path)}; sourceTree = "<absolute>"; }}')
    add(f"build:{path}", f"{{isa = PBXBuildFile; fileRef = {ident('ref:' + path)}; }}")
    build_files.append(f"{ident('build:' + path)} /* {name} in Sources */")
    source_refs.append(f"{ident('ref:' + path)} /* {name} */")

resource_build = []
for path, name in resources:
    kind = "net.daringfireball.markdown" if name.endswith(".md") else "text"
    add(f"ref:{path}", f'{{isa = PBXFileReference; lastKnownFileType = {kind}; name = {q(name)}; path = {q(path)}; sourceTree = "<absolute>"; }}')
    add(f"build:{path}", f"{{isa = PBXBuildFile; fileRef = {ident('ref:' + path)}; }}")
    resource_build.append(f"{ident('build:' + path)} /* {name} in Resources */")
    source_refs.append(f"{ident('ref:' + path)} /* {name} */")

add("ref:catalog", f'{{isa = PBXFileReference; lastKnownFileType = folder.assetcatalog; name = Assets.xcassets; path = {q(catalog[0])}; sourceTree = "<absolute>"; }}')
add("build:catalog", f"{{isa = PBXBuildFile; fileRef = {ident('ref:catalog')}; }}")
resource_build.append(f"{ident('build:catalog')} /* Assets.xcassets in Resources */")
source_refs.append(f"{ident('ref:catalog')} /* Assets.xcassets */")
add("ref:plist", f'{{isa = PBXFileReference; lastKnownFileType = text.plist.xml; name = Info.plist; path = {q(plist[0])}; sourceTree = "<absolute>"; }}')
source_refs.append(f"{ident('ref:plist')} /* Info.plist */")
add("ref:product", '{isa = PBXFileReference; explicitFileType = wrapper.application; includeInIndex = 0; path = "H-UI.app"; sourceTree = BUILT_PRODUCTS_DIR; }')

add("group:main", "{isa = PBXGroup; children = (" + ", ".join([ident("group:sources"), ident("group:products")]) + "); sourceTree = \"<group>\"; }")
add("group:sources", "{isa = PBXGroup; children = (" + ", ".join(source_refs) + "); name = Sources; sourceTree = \"<group>\"; }")
add("group:products", f"{{isa = PBXGroup; children = ({ident('ref:product')}); name = Products; sourceTree = \"<group>\"; }}")

add("phase:sources", "{isa = PBXSourcesBuildPhase; buildActionMask = 2147483647; files = (" + ", ".join(build_files) + "); runOnlyForDeploymentPostprocessing = 0; }")
add("phase:frameworks", "{isa = PBXFrameworksBuildPhase; buildActionMask = 2147483647; files = (); runOnlyForDeploymentPostprocessing = 0; }")
add("phase:resources", "{isa = PBXResourcesBuildPhase; buildActionMask = 2147483647; files = (" + ", ".join(resource_build) + "); runOnlyForDeploymentPostprocessing = 0; }")

common = {
    "ALWAYS_SEARCH_USER_PATHS": "NO", "SDKROOT": "iphoneos", "IPHONEOS_DEPLOYMENT_TARGET": "18.0",
    "SWIFT_VERSION": "5.0", "TARGETED_DEVICE_FAMILY": '"1,2"', "ENABLE_USER_SCRIPT_SANDBOXING": "NO",
    "CLANG_ENABLE_MODULES": "YES", "SWIFT_EMIT_LOC_STRINGS": "NO",
}
def settings(d):
    return "{" + " ".join(f"{k} = {v};" for k, v in d.items()) + " }"

debug = {**common, "SWIFT_OPTIMIZATION_LEVEL": '"-Onone"', "ONLY_ACTIVE_ARCH": "YES", "DEBUG_INFORMATION_FORMAT": "dwarf"}
release = {**common, "SWIFT_OPTIMIZATION_LEVEL": '"-O"', "DEBUG_INFORMATION_FORMAT": '"dwarf-with-dsym"'}
add("config:project:debug", f"{{isa = XCBuildConfiguration; buildSettings = {settings(debug)}; name = Debug; }}")
add("config:project:release", f"{{isa = XCBuildConfiguration; buildSettings = {settings(release)}; name = Release; }}")
target = {
    "PRODUCT_BUNDLE_IDENTIFIER": q(bundle), "PRODUCT_NAME": q("H-UI"), "INFOPLIST_FILE": q(plist[0]),
    "GENERATE_INFOPLIST_FILE": "NO", "CODE_SIGN_STYLE": "Automatic", "DEVELOPMENT_TEAM": team,
    "ASSETCATALOG_COMPILER_APPICON_NAME": "AppIcon", "MARKETING_VERSION": "0.0.0", "CURRENT_PROJECT_VERSION": "1",
    "LD_RUNPATH_SEARCH_PATHS": '"$(inherited) @executable_path/Frameworks"', "SUPPORTED_PLATFORMS": '"iphoneos iphonesimulator"',
}
add("config:target:debug", f"{{isa = XCBuildConfiguration; buildSettings = {settings(target)}; name = Debug; }}")
add("config:target:release", f"{{isa = XCBuildConfiguration; buildSettings = {settings(target)}; name = Release; }}")
add("list:project", f"{{isa = XCConfigurationList; buildConfigurations = ({ident('config:project:debug')}, {ident('config:project:release')}); defaultConfigurationIsVisible = 0; defaultConfigurationName = Release; }}")
add("list:target", f"{{isa = XCConfigurationList; buildConfigurations = ({ident('config:target:debug')}, {ident('config:target:release')}); defaultConfigurationIsVisible = 0; defaultConfigurationName = Release; }}")
add("target", f"{{isa = PBXNativeTarget; buildConfigurationList = {ident('list:target')}; buildPhases = ({ident('phase:sources')}, {ident('phase:frameworks')}, {ident('phase:resources')}); buildRules = (); dependencies = (); name = \"H-UI\"; productName = \"H-UI\"; productReference = {ident('ref:product')}; productType = \"com.apple.product-type.application\"; }}")
add("project", f"{{isa = PBXProject; attributes = {{BuildIndependentTargetsInParallel = 1; LastUpgradeCheck = 2700; TargetAttributes = {{{ident('target')} = {{CreatedOnToolsVersion = 27.3; DevelopmentTeam = {team}; }}; }}; }}; buildConfigurationList = {ident('list:project')}; compatibilityVersion = \"Xcode 14.0\"; developmentRegion = en; hasScannedForEncodings = 0; knownRegions = (en, Base); mainGroup = {ident('group:main')}; productRefGroup = {ident('group:products')}; projectDirPath = \"\"; projectRoot = \"\"; targets = ({ident('target')}); }}")

project = os.path.join(out, "H-UI.xcodeproj")
os.makedirs(project, exist_ok=True)
with open(os.path.join(project, "project.pbxproj"), "w") as handle:
    handle.write("// !$*UTF8*$!\n{\n\tarchiveVersion = 1;\n\tclasses = {\n\t};\n\tobjectVersion = 56;\n\tobjects = {\n")
    handle.write("\n".join(objects))
    handle.write(f"\n\t}};\n\trootObject = {ident('project')} /* Project object */;\n}}\n")
print(project)
PY
