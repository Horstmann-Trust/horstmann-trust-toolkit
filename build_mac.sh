#!/usr/bin/env bash
# Build the Horstmann Trust Toolkit installer for macOS:
#   1. three --onedir --windowed PyInstaller builds -> .app bundles
#   2. .pkg installer + drag-install .dmg -> installer_output/
#
# Must run on macOS (PyInstaller does not cross-build). Stamp the
# version first:  python set_version.py X.Y.Z
#
# Signing (optional — unsigned builds trip Gatekeeper):
#   SIGN_APP="Developer ID Application: Name (TEAMID)"   codesign the .apps
#   SIGN_PKG="Developer ID Installer: Name (TEAMID)"     productsign the .pkg
# After a signed pkg build, notarise for Gatekeeper-clean installs:
#   xcrun notarytool submit installer_output/HTToolkit-X.Y.Z.pkg \
#     --apple-id you@example.com --team-id TEAMID --password APP-SPECIFIC-PW \
#     --wait && xcrun stapler staple installer_output/HTToolkit-X.Y.Z.pkg
set -euo pipefail
cd "$(dirname "$0")"

VERSION=$(tr -d '[:space:]' < VERSION)
DIST=dist_mac
OUT=installer_output
PKG_ID=org.horstmanntrust.toolkit
APPS="StudbookQC PedigreeGen HTToolkit"

entry_point() {
  case "$1" in
    StudbookQC)  echo main.py ;;
    PedigreeGen) echo genetics_main.py ;;
    HTToolkit)   echo toolkit_main.py ;;
    *) echo "unknown app: $1" >&2; exit 1 ;;
  esac
}

# --noupx: UPX-packed binaries trigger antivirus false positives
for a in $APPS; do
  python3 -m PyInstaller --noconfirm --clean --onedir --name "$a" \
    --windowed --distpath "$DIST" --noupx \
    --osx-bundle-identifier "org.horstmanntrust.$(echo "$a" | tr 'A-Z' 'a-z')" \
    "$(entry_point "$a")"
  plist="$DIST/$a.app/Contents/Info.plist"
  /usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VERSION" "$plist" \
    2>/dev/null || \
    /usr/libexec/PlistBuddy -c "Add :CFBundleShortVersionString string $VERSION" "$plist"
done

if [ -n "${SIGN_APP:-}" ]; then
  echo "Signing .app bundles with: $SIGN_APP"
  for a in $APPS; do
    codesign --deep --force --options runtime --sign "$SIGN_APP" "$DIST/$a.app"
  done
fi

echo "Staging payload ..."
STAGE="$DIST/stage-root"
DMG_STAGE="$DIST/dmg-root"
rm -rf "$STAGE" "$DMG_STAGE"
mkdir -p "$STAGE/Horstmann Trust Toolkit" "$DMG_STAGE" "$OUT"
for a in $APPS; do
  cp -R "$DIST/$a.app" "$STAGE/Horstmann Trust Toolkit/"
  cp -R "$DIST/$a.app" "$DMG_STAGE/"
done
ln -sf /Applications "$DMG_STAGE/Applications"

# No-admin / unsigned-friendly install helper inside the .dmg
cat > "$DMG_STAGE/Install.command" <<'EOS'
#!/bin/bash
# Horstmann Trust Toolkit installer — copies the apps into
# ~/Applications and clears the download quarantine flag.
# No admin password needed. Safe to re-run (overwrites old copies).
SRC="$(cd "$(dirname "$0")" && pwd)"
DEST="$HOME/Applications/Horstmann Trust Toolkit"
mkdir -p "$DEST"
for app in StudbookQC PedigreeGen HTToolkit; do
  rm -rf "$DEST/$app.app"
  cp -R "$SRC/$app.app" "$DEST/"
done
xattr -dr com.apple.quarantine "$DEST" 2>/dev/null || true
echo ""
echo "Installed to: $DEST"
echo "Open 'HTToolkit' there to launch the toolkit hub."
echo ""
read -r -s -n1 -p "Press any key to close this window…" || true
EOS
chmod +x "$DMG_STAGE/Install.command"

cat > "$DMG_STAGE/README-INSTALL.txt" <<'EOS'
Horstmann Trust Toolkit — installation
======================================

Easiest: double-click "Install.command".
It copies the three apps into ~/Applications/Horstmann Trust Toolkit
(no admin needed) and removes the download-quarantine flag.

If Install.command is blocked by macOS ("unidentified developer"):
  1. Copy the three .app files anywhere you like (e.g. /Applications).
  2. First launch: attempt to open the app, it will be refused, then go
     System Settings → Privacy & Security → "Open Anyway".
  — or, in Terminal:
     xattr -dr com.apple.quarantine "/path/to/StudbookQC.app"
     (repeat for PedigreeGen.app and HTToolkit.app)

The .pkg variant installs to /Applications/Horstmann Trust Toolkit
system-wide (asks for admin).
EOS

PKG="$OUT/HTToolkit-$VERSION.pkg"
echo "Building $PKG ..."
if [ -n "${SIGN_PKG:-}" ]; then
  pkgbuild --root "$STAGE" --identifier "$PKG_ID" --version "$VERSION" \
    --install-location "/Applications" "$DIST/unsigned.pkg"
  productsign --sign "$SIGN_PKG" "$DIST/unsigned.pkg" "$PKG"
  rm "$DIST/unsigned.pkg"
else
  pkgbuild --root "$STAGE" --identifier "$PKG_ID" --version "$VERSION" \
    --install-location "/Applications" "$PKG"
fi

DMG="$OUT/HTToolkit-$VERSION.dmg"
echo "Building $DMG ..."
hdiutil create -volname "Horstmann Trust Toolkit $VERSION" \
  -srcfolder "$DMG_STAGE" -ov -format UDZO "$DMG"

cat <<EOF

Done: $PKG
      $DMG

The .pkg installs the three apps into /Applications/Horstmann Trust Toolkit/.
EOF
if [ -z "${SIGN_APP:-}" ]; then
  echo "Unsigned build — users must right-click > Open the first time"
  echo "(or: xattr -d com.apple.quarantine on the apps). See the"
  echo "SIGN_APP/SIGN_PKG notes at the top of this script for signed builds."
fi
