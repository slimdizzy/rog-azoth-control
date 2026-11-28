# ROG Azoth Control

Native GTK4 / Libadwaita control center for the **ASUS ROG Azoth** mechanical keyboard on Linux (Ubuntu/GNOME), built in Python with zero extra system dependencies.

## Features

### OLED Display (Phase 1)
- **Built-in Animations (1–5):** Switch between all 5 firmware animations stored on the keyboard (survive reboots with no daemon).
- **OLED Power & Brightness:** Toggle the screen on/off and adjust brightness (0–100%).
- **Custom Image & Animated GIF Upload:** Automatically fits any PNG, JPEG, GIF, WebP, or BMP to 208×64 with 4-bit Bayer dithering and uploads it to the keyboard.
- **Live Digital Clock:** Keeps the keyboard's OLED clock synced every minute via a lightweight `systemd --user` service (`azoth-clock.service`), even when the app window is closed or the screen is locked, and re-syncs automatically on wake/unlock (supports 12-hour and 24-hour formats).
- **Live Audio Visualizer:** Real-time 26-band FFT spectrum analyzer (Bars, Mirrored, or Line) capturing PipeWire/PulseAudio desktop audio.

### RGB Lighting (Phase 2)
- **Onboard Effects:** All 10 firmware effects (Static, Breathing, Color Cycle, Reactive, Rainbow, Ripple, Starry Night, Quicksand, Current, and Raindrop).
- **Color & Behavior Controls:** Backlight power, brightness (0–100%), single/double/random color modes, primary/secondary color pickers, speed, direction, and thickness.

### Key Remapping (Phase 3)
- **Interactive 75% Keyboard Map:** Click any of the 81 keys to remap it to another keyboard key, media action (Mute, Volume, Play/Pause, Next/Previous, Stop), mouse button (Left/Right Click), or Copilot.
- **Onboard Persistence & Reset:** Saved directly to keyboard onboard memory (`0x51 0x20` + `0x50 0x55`) with per-key undo and full factory reset.

### Control Knob (Phase 4)
- **Carousel Functions:** Enable or disable System Volume, Media Track, Keyboard Brightness, OLED Brightness, Lighting Effect, and Custom Function (`0x71 0x00`).
- **Custom Bindings:** Bind Turn Up, Press, and Turn Down to any key, media action, mouse click, or Copilot (`0x71 0x01`), with one-click reset to defaults.

### Power, Debounce & Onboard Profiles (Phase 5)
- **Onboard Profiles:** Switch between Profiles 1–5 and Default (`0x51 0x00`), matching `Fn + 1–6`.
- **Wireless Power Management:** Configure sleep timeout (`0x51 0x38`: 1–10 min or Never), low battery alert threshold (`0x51 0x3A`), power saving mode (`0x51 0x39`), and live battery polling.
- **Switch Debounce Tuning:** Tune key debounce timing from `15 ms` to `50 ms` (`0x6C`), saved directly to keyboard onboard memory.

### Desktop Integration & CLI
- **GNOME System Tray:** Closes cleanly into Ubuntu's top bar with quick toggles for OLED animations, clock, audio visualizer, OLED power, and RGB lighting power.
- **CLI Support:** Automate changes from scripts or shortcuts (forwards to the running tray app when active):
  ```bash
  azoth-control --status
  azoth-control --preset 3
  azoth-control --brightness 70
  azoth-control --power off
  azoth-control --image ~/Pictures/logo.gif
  azoth-control --rgb-power on --rgb-effect rainbow --rgb-brightness 80
  azoth-control --rgb-effect static --rgb-color "#ff2e63"
  azoth-control --profile 2
  azoth-control --minimized
  ```

## Installation

### Requirements
- Linux with Python 3, `python3-gi`, GTK 4, Libadwaita, and Pillow (`python3-pil`)
- PipeWire (`pw-record`) or PulseAudio (`parec`) for the live audio visualizer

### Install
```bash
git clone git@github.com:slimdizzy/rog-azoth-control.git
cd rog-azoth-control
./install.sh
```

### USB Permission Setup (One-Time)
The keyboard's vendor HID interface (`/dev/hidraw*` for `0b05:1a83`, `1a85`, `1ace`) requires a `udev` rule so your user can access it without `sudo`.

Either click **"Enable Access"** in the app's top banner, or run:
```bash
sudo ./data/install-udev.sh
```

## Upgrade Roadmap
See [ROADMAP.md](ROADMAP.md) for the planned evolution into a complete ROG Azoth Control Center (Key Remapping, Control Knob, Power & Profiles).

## Credits
The ASUS ROG Azoth USB HID protocol implementation is based on the reverse-engineering and protocol work in [peraltcant/omaglow](https://github.com/peraltcant/omaglow) (originally built for Arch/Hyprland).
