#!/bin/bash
set -euo pipefail

root="$(cd "$(dirname "$0")" && pwd)"
swift build --package-path "$root" -c release
bin="$(swift build --package-path "$root" -c release --show-bin-path)"
staging="$(mktemp -d)"
trap 'rm -rf "$staging"' EXIT

bundle="$staging/Statquest.app"
mkdir -p "$bundle/Contents/MacOS" "$bundle/Contents/Resources"
install -m 755 "$bin/Statquest" "$bundle/Contents/MacOS/Statquest"
install -m 644 "$root/Resources/Info.plist" "$bundle/Contents/Info.plist"

mkdir "$staging/Icon.iconset"
swift "$root/Resources/MakeIcon.swift" "$staging/icon.png"
for size in 16 32 128 256 512; do
  sips -z "$size" "$size" "$staging/icon.png" --out "$staging/Icon.iconset/icon_${size}x${size}.png" >/dev/null
  pixels=$((size * 2))
  sips -z "$pixels" "$pixels" "$staging/icon.png" --out "$staging/Icon.iconset/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$staging/Icon.iconset" -o "$bundle/Contents/Resources/Statquest.icns"
codesign --force --sign - "$bundle"
codesign --verify --strict "$bundle"

mkdir -p "$root/dist"
ditto "$bundle" "$root/dist/Statquest.app"
printf 'Pakiet: %s\n' "$root/dist/Statquest.app"
