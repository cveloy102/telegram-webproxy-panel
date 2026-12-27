#!/bin/bash
# AutoTurn Relay: build and verify a local, ad-hoc-signed macOS disk image.
set -euo pipefail
export LC_ALL=C DOTNET_NOLOGO=1 DOTNET_CLI_TELEMETRY_OPTOUT=1
fail() { printf '%s\n' "$*" >&2; exit 1; }
usage() { printf 'Usage: %s [osx-x64|osx-arm64] [new-output-directory]\n' "$0"; }
[[ "$(uname -s)" == Darwin ]] || fail 'Build on macOS with Apple Command Line Tools.'
[[ $# -le 2 ]] || { usage >&2; exit 2; }
case "${1:-$(uname -m)}" in
  x86_64|osx-x64) rid=osx-x64; arch=x86_64 ;;
  arm64|osx-arm64) rid=osx-arm64; arch=arm64 ;;
  -h|--help) usage; exit 0 ;;
  *) usage >&2; exit 2 ;;
esac
root="$(cd "$(dirname "$0")/../.." && pwd -P)"
dotnet="${DOTNET:-dotnet}"
command -v "$dotnet" >/dev/null || fail 'Install .NET 10 SDK or set DOTNET to its executable.'
for tool in codesign hdiutil iconutil sips lipo ditto rsync python3 shasum; do
  command -v "$tool" >/dev/null || fail "Missing tool: $tool"
done
case "$("$dotnet" --version)" in 10.*) ;; *) fail 'Select the .NET 10 SDK before packaging.';; esac
version="$(python3 - "$root/App/RelayDesk.csproj" <<'PY'
import re, sys, xml.etree.ElementTree as ET
v = ET.parse(sys.argv[1]).getroot().findtext("./PropertyGroup/Version", "")
if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", v):
    sys.exit("Expected a numeric three-part release version in App/RelayDesk.csproj")
print(v)
PY
)"
out="${2:-$root/out/macos/$version/$rid}"
[[ ! -e "$out" && ! -L "$out" ]] || fail "Output already exists, choose another: $out"
work="$(mktemp -d "${TMPDIR:-/tmp}/autoturn-relay-macos.XXXXXXXX")"
mounted=false
cleanup() {
  if [[ "$mounted" == true ]]; then
    hdiutil detach "$work/mount" >/dev/null || { printf 'Could not eject test image; left %s intact.\n' "$work" >&2; return 1; }
  fi
  rm -rf -- "$work"
}
trap cleanup EXIT
# Separate obj/, bin/ and RID-specific lock resolution from the Windows tree and parallel tests.
mkdir -p "$work/src/App" "$work/image" "$work/publish"
cp "$root/Directory.Build.props" "$work/src/"
rsync -a --exclude='/bin/' --exclude='/obj/' --exclude='/.avalonia-build-tasks/' "$root/App/" "$work/src/App/"
# Runtime deps stay alongside the apphost; no extractions from the .app are needed at launch.
project="$work/src/App/RelayDesk.csproj"
props=(-p:Configuration=Release -p:SelfContained=true -p:UseAppHost=true -p:PublishSingleFile=true
       -p:IncludeNativeLibrariesForSelfExtract=false -p:DebugType=None -p:DebugSymbols=false)
"$dotnet" restore "$project" -r "$rid" "${props[@]}"
# The RID-specific resolve must not silently update a package version/content hash pinned by Windows.
python3 - "$root/App/packages.lock.json" "$work/src/App/packages.lock.json" <<'PY'
import json, sys
def graph(path):
    with open(path) as f:
        return json.load(f)["dependencies"]["net10.0"]
a,b=map(graph,sys.argv[1:])
if set(a) != set(b):
    sys.exit("Unexpected platform-neutral dependency set: " + ", ".join(sorted(set(a) ^ set(b))))
for k, pin in a.items():
    resolved = b.get(k, {})
    if all(resolved.get(p) == pin.get(p) for p in ("resolved", "contentHash")):
        continue
    # The single-file analyzer is an SDK build tool, not an application dependency.
    # Windows used SDK's 10.0.12 pin. .NET SDK 10.0.405 uses the official 10.0.16 tool.
    if (k == "Microsoft.NET.ILLink.Tasks" and resolved.get("resolved") == "10.0.16"
            and resolved.get("contentHash") == "Q9Ipt6b/cL2Kf6bxu432xjUUccvzBcsUq/4Ki8a+ZcDvs2Vz4U4jmVzt/iOKfFooEXmiLS4NQPgp/GmOny8y/Q=="):
        continue
    sys.exit("Unexpected change to pinned dependency: "+k)
PY
"$dotnet" publish "$project" --no-restore -c Release -r "$rid" --self-contained true "${props[@]}" -o "$work/publish"
name="AutoTurn Relay"
app="$work/image/$name.app"
exe=AutoTurnRelay
mac="$app/Contents/MacOS"
resources="$app/Contents/Resources"
mkdir -p "$mac" "$resources" "$work/Relay.iconset"
ditto "$work/publish" "$mac"
[[ -x "$mac/$exe" ]] || fail 'The published native apphost is missing.'
cp "$root/App/Fonts/OFL.txt" "$resources/Fonts-OFL.txt"
# Keep the existing application artwork, including alpha, at all required ICNS sizes.
/usr/bin/sips -s format png "$root/App/app.ico" --out "$work/icon.png" >/dev/null
for size in 16 32 128 256 512; do
  /usr/bin/sips -s format png -z "$size" "$size" "$work/icon.png" \
    --out "$work/Relay.iconset/icon_${size}x${size}.png" >/dev/null
  pixels=$((size*2))
  /usr/bin/sips -s format png -z "$pixels" "$pixels" "$work/icon.png" \
    --out "$work/Relay.iconset/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$work/Relay.iconset" -o "$resources/Relay.icns"
python3 - "$app/Contents/Info.plist" "$version" <<'PY'
import plistlib, sys
with open(sys.argv[1], "wb") as f:
    plistlib.dump(dict(CFBundleName="AutoTurn Relay", CFBundleDisplayName="AutoTurn Relay",
        CFBundleIdentifier="ru.hl200.autoturn-relay", CFBundleExecutable="AutoTurnRelay",
        CFBundleInfoDictionaryVersion="6.0", CFBundlePackageType="APPL",
        CFBundleShortVersionString=sys.argv[2], CFBundleVersion=sys.argv[2], CFBundleIconFile="Relay.icns",
        LSApplicationCategoryType="public.app-category.utilities", LSMinimumSystemVersion="15.0",
        NSHighResolutionCapable=True), f)
PY
plutil -lint "$app/Contents/Info.plist"
while IFS= read -r -d '' item; do
  case "$(file -b "$item")" in
    *Mach-O*)
      lipo "$item" -verify_arch "$arch" || fail "Wrong architecture: $item"
      # Leave valid upstream signatures intact. Seal unsigned code before the outer bundle.
      if [[ "$item" != "$mac/$exe" ]] && ! codesign --verify --strict "$item" >/dev/null 2>&1; then
        codesign --force --sign - "$item"
      fi ;;
  esac
done < <(find "$mac" -type f -print0)
codesign --force --sign - "$app"
codesign --verify --deep --strict --verbose=2 "$app"
ln -s /Applications "$work/image/Applications"
dmg="AutoTurnRelay-$version-$rid.dmg"
hdiutil create -quiet -volname "$name" -fs HFS+ -srcfolder "$work/image" -format UDZO "$work/$dmg"
hdiutil verify "$work/$dmg"
mkdir "$work/mount"
hdiutil attach -quiet -readonly -nobrowse -mountpoint "$work/mount" "$work/$dmg"
mounted=true
[[ "$(readlink "$work/mount/Applications")" == /Applications ]] || fail 'DMG has no Applications link.'
[[ -x "$work/mount/$name.app/Contents/MacOS/$exe" ]] || fail 'DMG has no executable apphost.'
codesign --verify --deep --strict --verbose=2 "$work/mount/$name.app"
hdiutil detach "$work/mount"
mounted=false
# Fresh destination only; never replace the user's previous app or image.
mkdir -p "$(dirname "$out")"
mkdir "$out"
mv "$work/$dmg" "$out/$dmg"
mv "$app" "$out/$name.app"
(cd "$out" && shasum -a 256 "$dmg" > "$dmg.sha256" && shasum -a 256 -c "$dmg.sha256")
printf '\nApp: %s/%s.app\nDMG: %s/%s\n' "$out" "$name" "$out" "$dmg"
