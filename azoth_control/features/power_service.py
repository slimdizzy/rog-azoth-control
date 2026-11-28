"""Power management, switch debounce, and onboard profile controller."""

from __future__ import annotations

import threading

from azoth_control.config import AppState
from azoth_control.device import protocol
from azoth_control.features.oled_service import OledController


class PowerController:
    """Applies power, debounce, and profile packets and persists AppState."""

    def __init__(self, state: AppState, oled_controller: OledController) -> None:
        self._state = state
        self._oled = oled_controller
        self._lock = threading.Lock()

    @property
    def state(self) -> AppState:
        return self._state

    def _apply(
        self,
        packets: list[bytes],
        update_fn,
    ) -> bool:
        """Send HID packets while holding the controller lock, mutating state only on success."""
        with self._lock:
            snapshot_attrs = (
                "active_profile",
                "sleep_timeout",
                "battery_alert",
                "power_saving",
                "debounce_ms",
            )
            backup = {attr: getattr(self._state, attr) for attr in snapshot_attrs}
            ok = self._oled.send_packets(packets)
            if ok:
                update_fn()
                self._state.save()
            else:
                for attr, val in backup.items():
                    setattr(self._state, attr, val)
        self._oled.notify_changed()
        return ok

    def set_profile(self, profile: int) -> bool:
        """Switch active onboard profile (1-5, or 6 for Default)."""
        valid = {opt_id for opt_id, _ in protocol.PROFILE_OPTIONS}
        target = profile if profile in valid else protocol.DEFAULT_PROFILE
        packets = [protocol.switch_profile(target)]
        return self._apply(
            packets,
            lambda: setattr(self._state, "active_profile", target),
        )

    def set_sleep_timeout(self, index: int) -> bool:
        """Set wireless sleep timeout (0..4 for 1/2/3/5/10 min, 0xFF for Never)."""
        valid = {opt_id for opt_id, _ in protocol.SLEEP_OPTIONS}
        target = index if index in valid else protocol.DEFAULT_SLEEP_TIMEOUT
        packets = [protocol.sleep_timeout(target), protocol.save()]
        return self._apply(
            packets,
            lambda: setattr(self._state, "sleep_timeout", target),
        )

    def set_battery_alert(self, percent: int) -> bool:
        """Set low-battery alert threshold (10..50%)."""
        valid = {opt_id for opt_id, _ in protocol.BATTERY_ALERT_OPTIONS}
        target = percent if percent in valid else protocol.DEFAULT_BATTERY_ALERT
        packets = [protocol.battery_alert(target), protocol.save()]
        return self._apply(
            packets,
            lambda: setattr(self._state, "battery_alert", target),
        )

    def set_power_saving(self, mode: int) -> bool:
        """Set battery power-saving mode (0=Off, 1=Lights Off, 2=Dim Lights)."""
        valid = {opt_id for opt_id, _ in protocol.POWER_SAVING_OPTIONS}
        target = mode if mode in valid else protocol.DEFAULT_POWER_SAVING
        packets = [protocol.power_saving(target), protocol.save()]
        return self._apply(
            packets,
            lambda: setattr(self._state, "power_saving", target),
        )

    def set_debounce_ms(self, ms: int) -> bool:
        """Set switch debounce interval in milliseconds (15..50 ms)."""
        valid = {opt_id for opt_id, _ in protocol.DEBOUNCE_OPTIONS}
        target = ms if ms in valid else protocol.DEFAULT_DEBOUNCE_MS
        packets = [protocol.debounce(target), protocol.save()]
        return self._apply(
            packets,
            lambda: setattr(self._state, "debounce_ms", target),
        )

    def reset_defaults(self) -> bool:
        """Restore default sleep, low-battery alert, power-saving, and debounce settings."""
        packets = [
            protocol.sleep_timeout(protocol.DEFAULT_SLEEP_TIMEOUT),
            protocol.battery_alert(protocol.DEFAULT_BATTERY_ALERT),
            protocol.power_saving(protocol.DEFAULT_POWER_SAVING),
            protocol.debounce(protocol.DEFAULT_DEBOUNCE_MS),
            protocol.save(),
        ]

        def _restore() -> None:
            self._state.sleep_timeout = protocol.DEFAULT_SLEEP_TIMEOUT
            self._state.battery_alert = protocol.DEFAULT_BATTERY_ALERT
            self._state.power_saving = protocol.DEFAULT_POWER_SAVING
            self._state.debounce_ms = protocol.DEFAULT_DEBOUNCE_MS

        return self._apply(packets, _restore)
