#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

VERSION="$(python3 -c '
import re, pathlib
text = pathlib.Path("'"${REPO_ROOT}"'/azoth_control/__init__.py").read_text(encoding="utf-8")
m = re.search(r"APP_VERSION\s*=\s*\"([^\"]+)\"", text)
if not m:
    raise SystemExit("APP_VERSION not found")
print(m.group(1))
')"

PKG_NAME="rog-azoth-control"
STAGING="$(mktemp -d)"
trap 'rm -rf "${STAGING}"' EXIT

APP_SHARE="${STAGING}/usr/share/${PKG_NAME}"
install -d \
    "${STAGING}/DEBIAN" \
    "${STAGING}/usr/bin" \
    "${APP_SHARE}/data" \
    "${STAGING}/usr/share/applications" \
    "${STAGING}/usr/share/icons/hicolor/scalable/apps" \
    "${STAGING}/usr/lib/systemd/user" \
    "${STAGING}/etc/udev/rules.d" \
    "${STAGING}/usr/share/doc/${PKG_NAME}"

install -m 0755 "${REPO_ROOT}/azoth-control" "${APP_SHARE}/azoth-control"
cp -a "${REPO_ROOT}/azoth_control" "${APP_SHARE}/azoth_control"
find "${APP_SHARE}/azoth_control" -type d -name "__pycache__" -exec rm -rf {} +
find "${APP_SHARE}/azoth_control" -type f -name "*.py[co]" -delete

install -m 0644 "${REPO_ROOT}/data/70-rog-azoth.rules" "${APP_SHARE}/data/70-rog-azoth.rules"
install -m 0755 "${REPO_ROOT}/data/install-udev.sh" "${APP_SHARE}/data/install-udev.sh"
install -m 0644 "${REPO_ROOT}/data/io.github.azoth_control.desktop" "${APP_SHARE}/data/io.github.azoth_control.desktop"

ln -s "../share/${PKG_NAME}/azoth-control" "${STAGING}/usr/bin/azoth-control"

sed 's|^Exec=azoth-control$|Exec=/usr/bin/azoth-control|' \
    "${REPO_ROOT}/data/io.github.azoth_control.desktop" \
    > "${STAGING}/usr/share/applications/io.github.azoth_control.desktop"
chmod 0644 "${STAGING}/usr/share/applications/io.github.azoth_control.desktop"

install -m 0644 "${REPO_ROOT}/data/io.github.azoth_control.svg" \
    "${STAGING}/usr/share/icons/hicolor/scalable/apps/io.github.azoth_control.svg"
install -m 0644 "${REPO_ROOT}/data/io.github.azoth_control-symbolic.svg" \
    "${STAGING}/usr/share/icons/hicolor/scalable/apps/io.github.azoth_control-symbolic.svg"

sed 's|^ExecStart=.*|ExecStart=/usr/bin/azoth-control --clock-daemon|' \
    "${REPO_ROOT}/data/azoth-clock.service" \
    > "${STAGING}/usr/lib/systemd/user/azoth-clock.service"
chmod 0644 "${STAGING}/usr/lib/systemd/user/azoth-clock.service"

install -m 0644 "${REPO_ROOT}/data/70-rog-azoth.rules" \
    "${STAGING}/etc/udev/rules.d/70-rog-azoth.rules"
install -m 0644 "${REPO_ROOT}/LICENSE" \
    "${STAGING}/usr/share/doc/${PKG_NAME}/copyright"

INSTALLED_SIZE="$(du -sk "${STAGING}/usr" "${STAGING}/etc" | awk '{s += $1} END {print s}')"

cat > "${STAGING}/DEBIAN/control" <<EOF
Package: ${PKG_NAME}
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: all
Installed-Size: ${INSTALLED_SIZE}
Maintainer: slimdizzy <slimdizzy@proton.me>
Homepage: https://github.com/slimdizzy/rog-azoth-control
Depends: python3 (>= 3.10), python3-gi, python3-gi-cairo, gir1.2-gtk-4.0, gir1.2-adw-1, python3-pil
Recommends: pipewire-bin | pulseaudio-utils
Description: Native GTK4 control center for the ASUS ROG Azoth keyboard
 Configure OLED animations, custom images/GIFs, live synced clock faces,
 PipeWire/PulseAudio spectrum visualizer, onboard RGB lighting effects,
 interactive 75% key remapping, 3-way control knob bindings, wireless power
 settings, switch debounce, and onboard profiles over USB or ROG Omni.
EOF

cat > "${STAGING}/DEBIAN/conffiles" <<'EOF'
/etc/udev/rules.d/70-rog-azoth.rules
EOF

cat > "${STAGING}/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
python3 -m compileall -q /usr/share/rog-azoth-control/azoth_control || true
udevadm control --reload-rules 2>/dev/null || true
udevadm trigger --subsystem-match=hidraw --action=change 2>/dev/null || true
update-desktop-database /usr/share/applications 2>/dev/null || true
gtk-update-icon-cache -f -t /usr/share/icons/hicolor 2>/dev/null || true
exit 0
EOF
chmod 0755 "${STAGING}/DEBIAN/postinst"

cat > "${STAGING}/DEBIAN/prerm" <<'EOF'
#!/bin/sh
set -e
find /usr/share/rog-azoth-control/azoth_control -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
exit 0
EOF
chmod 0755 "${STAGING}/DEBIAN/prerm"

cat > "${STAGING}/DEBIAN/postrm" <<'EOF'
#!/bin/sh
set -e
udevadm control --reload-rules 2>/dev/null || true
update-desktop-database /usr/share/applications 2>/dev/null || true
gtk-update-icon-cache -f -t /usr/share/icons/hicolor 2>/dev/null || true
exit 0
EOF
chmod 0755 "${STAGING}/DEBIAN/postrm"

DIST_DIR="${REPO_ROOT}/dist"
mkdir -p "${DIST_DIR}"
OUT_DEB="${DIST_DIR}/${PKG_NAME}_${VERSION}_all.deb"

dpkg-deb --build --root-owner-group "${STAGING}" "${OUT_DEB}"
ls -lh "${OUT_DEB}"
