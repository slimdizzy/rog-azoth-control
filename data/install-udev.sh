#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
install -Dm644 "${SCRIPT_DIR}/70-rog-azoth.rules" /etc/udev/rules.d/70-rog-azoth.rules
udevadm control --reload-rules
udevadm trigger --subsystem-match=hidraw --action=change
udevadm settle
echo "Installed /etc/udev/rules.d/70-rog-azoth.rules and applied permissions."
