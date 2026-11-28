#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

chmod +x "${SCRIPT_DIR}/azoth-control" "${SCRIPT_DIR}/data/install-udev.sh"

BIN_DIR="${HOME}/.local/bin"
mkdir -p "${BIN_DIR}"
ln -sf "${SCRIPT_DIR}/azoth-control" "${BIN_DIR}/azoth-control"

ICON_DIR="${HOME}/.local/share/icons/hicolor/scalable/apps"
mkdir -p "${ICON_DIR}"
cp "${SCRIPT_DIR}/data/io.github.azoth_control.svg" "${ICON_DIR}/"
cp "${SCRIPT_DIR}/data/io.github.azoth_control-symbolic.svg" "${ICON_DIR}/"
gtk-update-icon-cache -f -t "${HOME}/.local/share/icons/hicolor" 2>/dev/null || true

APP_DIR="${HOME}/.local/share/applications"
mkdir -p "${APP_DIR}"
sed "s|^Exec=azoth-control$|Exec=${BIN_DIR}/azoth-control|" \
    "${SCRIPT_DIR}/data/io.github.azoth_control.desktop" \
    > "${APP_DIR}/io.github.azoth_control.desktop"
update-desktop-database "${APP_DIR}" 2>/dev/null || true

SYSTEMD_DIR="${HOME}/.config/systemd/user"
mkdir -p "${SYSTEMD_DIR}"
cp "${SCRIPT_DIR}/data/azoth-clock.service" "${SYSTEMD_DIR}/azoth-clock.service"
systemctl --user daemon-reload 2>/dev/null || true

echo "Installed ROG Azoth Control:"
echo "  Launcher: ${BIN_DIR}/azoth-control"
echo "  Desktop:  ${APP_DIR}/io.github.azoth_control.desktop"
echo "  Icons:    ${ICON_DIR}/"
echo "  Service:  ${SYSTEMD_DIR}/azoth-clock.service"

if [[ ! -f /etc/udev/rules.d/70-rog-azoth.rules ]]; then
    echo ""
    echo "Next step (one-time USB HID permission):"
    echo "  sudo ${SCRIPT_DIR}/data/install-udev.sh"
    echo "(Or launch ROG Azoth Control and click 'Enable Access' in the banner.)"
fi
