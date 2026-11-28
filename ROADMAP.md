# ROG Azoth Control Center — Upgrade Roadmap

This codebase is intentionally structured so new ASUS ROG Azoth capabilities can be added cleanly as modular feature controllers + GTK4/Libadwaita sidebar pages without rewriting the transport, tray, or UI shell.

## Architecture Overview

```
azoth_control/
├── device/
│   ├── hidraw.py      # Shared USB HID discovery (1A83 wired / 1A85 dongle / 1ACE Omni) + locking
│   └── protocol.py    # 64-byte HID report builders (OLED done; future opcodes plug in here)
├── features/
│   ├── oled_image.py  # 208×64 4-bit Bayer encoder/decoder
│   ├── spectrum.py    # PipeWire 26-band FFT engine
│   └── oled_service.py# OLED state + live clock/music workers
└── ui/
    ├── window.py      # Adw.NavigationSplitView sidebar (already wired for future modules)
    ├── oled_page.py   # Phase 1 active page
    └── tray.py        # Native D-Bus StatusNotifierItem + dbusmenu
```

---

## Phase 1 — OLED Display & System Tray (Complete)
- [x] Auto-detect wired (`1a83`), 2.4 GHz dongle (`1a85`), and Omni receiver (`1ace`)
- [x] Built-in firmware animations 1–6 (`0x61 0x00`)
- [x] OLED power (`0x69`) and brightness (`0x68`)
- [x] Custom static image & animated GIF upload (`0x61 0x01/0x02/0x03`) with 4×4 Bayer dithering
- [x] Live Clock (`0x63`) and Live PipeWire Audio Spectrum (`0x67`, 3 styles)
- [x] GTK4/Libadwaita UI, desktop launcher, custom icons, and Ubuntu GNOME systray

---

## Phase 2 — RGB Lighting (`features/lighting_service.py` + `ui/lighting_page.py`)
- [x] `protocol.lighting()` and `protocol.lighting_off()` using opcode `0x51 0x2C`:
  - [x] All 10 onboard effects: Static, Breathing, Color Cycle, Reactive, Rainbow, Ripple, Starry Night, Quicksand, Current, Raindrop
  - [x] Brightness (0–100%), speed (fast/normal/slow), single/double/random colors, direction, thickness
- [x] Wire `ui/lighting_page.py` into the `"lighting"` slot in `window.py`, tray quick toggle, and CLI flags
- [ ] Optional Phase 2b: Aura Sync direct per-key studio (`0xC0 0x81`, 15 LEDs per packet) for custom per-key layouts

## Phase 3 — Key Remapping (`features/keymap_service.py` + `ui/keys_page.py`)
- [x] `protocol.remap_key(key, code, param)` using opcode `0x51 0x20`
- [x] ROG Azoth 75% key matrix layout map (`device/keymap.py`)
- [x] Interactive visual keyboard map in `ui/keys_page.py` to rebind keys to standard keys, media keys, mouse actions, Copilot, or reset defaults (`0xFF 0x00`)

## Phase 4 — Control Knob (`features/knob_service.py` + `ui/knob_page.py`)
- [x] `protocol.knob_function(func, enabled)` (`0x71 0x00`) and `protocol.knob_custom(slot, code, param)` (`0x71 0x01`)
- [x] Toggle which functions appear in the 3-way knob carousel (Volume, Media, RGB Brightness, OLED Brightness, Lighting Effect, Custom)
- [x] Bind custom Scroll Up (`0xA4`), Click (`0xA5`), and Scroll Down (`0xA6`) actions

## Phase 5 — Power, Debounce & Onboard Profiles (`features/power_service.py` + `ui/power_page.py`) ✓
- [x] Sleep timeout (`0x51 0x38`: 1/2/3/5/10 min or never)
- [x] Low battery alert threshold (`0x51 0x3A`) & power-saving behavior (`0x51 0x39`)
- [x] Switch debounce tuning (`0x6C`, 15–50 ms)
- [x] Profile switcher (`0x51 0x00`, profiles 1–5 + default 6) synced with `Fn + 1–6` and `--profile` CLI / D-Bus action
- [x] Optional systemd user unit / GNOME Autostart toggle (`~/.config/autostart/io.github.azoth_control.desktop`) -> *(clock sync `azoth-clock.service` + login autostart toggle already implemented in Phase 1)*
