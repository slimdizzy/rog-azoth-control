<p align="center">
  <img src="data/io.github.azoth_control.svg" alt="ROG Azoth Control" width="128" height="128" />
</p>

<h1 align="center">ROG Azoth Control</h1>

<p align="center">
  Native GTK4 / Libadwaita control center (<code>v1.0.0</code>) for the <strong>ASUS ROG Azoth</strong> mechanical keyboard on Linux, built in Python with no heavy runtimes.
</p>

**Supported connections:**
- USB-C wired (`0b05:1a83`)
- 2.4 GHz wireless dongle (`0b05:1a85`)
- ROG Omni Receiver (`0b05:1ace`)

---

## Screenshots

<p align="center">
  <img src="docs/screenshots/oled.png" alt="OLED Display — Animations, Custom GIFs, Live Clock &amp; Audio Visualizer" width="820" />
  <br />
  <sub><strong>OLED Display</strong> — Built-in animations, custom image/GIF upload, synced live clock &amp; 26-band audio visualizer</sub>
</p>

| RGB Lighting | Key Remapping |
| :---: | :---: |
| ![RGB Lighting](docs/screenshots/lighting.png) | ![Key Remapping](docs/screenshots/keys.png) |
| **Control Knob** | **Power &amp; Profiles** |
| ![Control Knob](docs/screenshots/knob.png) | ![Power &amp; Profiles](docs/screenshots/power.png) |

---

## Quick Install (Step by Step)

### Option A: `.deb` Package (Ubuntu / Debian / Pop!_OS / Linux Mint — Easiest)

Download the latest `.deb` from the [GitHub Releases](https://github.com/slimdizzy/rog-azoth-control/releases) page (for example `rog-azoth-control_1.0.0_all.deb`), or build it locally with `./scripts/build-deb.sh`, then install it with one command:

```bash
sudo apt install ./rog-azoth-control_1.0.0_all.deb
```

That automatically installs all Python/GTK4 dependencies, desktop menu entry, icons, `azoth-clock.service`, and the USB keyboard `udev` rule.
- If the keyboard still shows disconnected right after installing, unplug and replug the USB cable or wireless dongle.
- Launch **ROG Azoth Control** from your application menu (or run `azoth-control`).
- Uninstall anytime with: `sudo apt remove rog-azoth-control`

---

### Option B: Install from Source (Fedora / Arch / Any Distro)

Open your terminal and copy-paste each step in order.

### Step 1: Install required system packages

Choose your Linux distribution:

**Ubuntu / Debian / Pop!_OS / Linux Mint:**
```bash
sudo apt update
sudo apt install -y git python3 python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 python3-pil pipewire-bin
```

**Fedora:**
```bash
sudo dnf install -y git python3 python3-gobject python3-cairo gtk4 libadwaita python3-pillow pipewire-utils
```

**Arch / Manjaro / EndeavourOS:**
```bash
sudo pacman -S --needed git python python-gobject python-cairo gtk4 libadwaita python-pillow pipewire
```

### Step 2: Download and install ROG Azoth Control

```bash
git clone https://github.com/slimdizzy/rog-azoth-control.git ~/rog-azoth-control
cd ~/rog-azoth-control
./install.sh
```

> **Note:** Keep the `~/rog-azoth-control` folder after installing — your launcher (`~/.local/bin/azoth-control`) links directly to it.

### Step 3: Grant USB keyboard access (one-time)

Linux blocks normal user apps from talking directly to raw USB HID devices (`hidraw`) by default. Install the `udev` rule so ROG Azoth Control can communicate with your keyboard without `sudo`:

```bash
sudo ~/rog-azoth-control/data/install-udev.sh
```

*(Alternatively, you can launch the app first and click **Enable Access** in the top banner.)*

If your keyboard still shows as disconnected or lacking permission right after this step, unplug the USB cable or wireless dongle for 2 seconds and plug it back in.

### Step 4: Launch the app

- Open **ROG Azoth Control** from your desktop application menu, **or**
- Run it from a terminal:
  ```bash
  ~/.local/bin/azoth-control
  ```

Closing the window keeps ROG Azoth Control running quietly in your top-bar system tray. To exit completely, click the tray icon and choose **Quit**.

---

## Features

### OLED Display
- **Built-in Animations (1–5):** Switch between all 5 firmware animations stored on the keyboard (survive reboots with no daemon).
- **OLED Power & Brightness:** Toggle the screen on/off and adjust brightness (0–100%).
- **Custom Image & Animated GIF Upload:** Automatically fits any PNG, JPEG, GIF, WebP, or BMP to 208×64 with 4-bit Bayer dithering and uploads it to the keyboard.
- **Live Digital Clock:** 5 selectable clock faces (**Modern**, **Retro**, **Minimal**, **Analog**, **Firmware**) kept synced in the background by `azoth-clock.service` (`systemd --user`), even when the app window is closed or the screen is locked, with 12-hour/24-hour support and automatic wake/unlock re-sync. The four custom faces render in RAM with zero flash wear; **Firmware Native** uses the keyboard's built-in clock mode (which never blanks when idle).
- **Live Audio Visualizer:** Real-time 26-band FFT spectrum analyzer (**Bars**, **Mirrored**, or **Line**) capturing PipeWire/PulseAudio desktop audio.

### RGB Lighting
- **Onboard Effects:** All 10 firmware effects (**Static**, **Breathing**, **Color Cycle**, **Reactive**, **Rainbow**, **Ripple**, **Starry Night**, **Quicksand**, **Current**, and **Raindrop**).
- **Color & Behavior Controls:** Backlight power, brightness (0–100%), single/double/random color modes, primary/secondary color pickers, speed, direction, and thickness.

### Key Remapping
- **Interactive 75% Keyboard Map:** Click any of the 81 keys to remap it to another keyboard key, media action (**Mute**, **Volume**, **Play/Pause**, **Next/Previous**, **Stop**), mouse button (**Left/Right Click**), or **Copilot**.
- **Onboard Persistence & Reset:** Saved directly to keyboard onboard memory (`0x51 0x20` + `0x50 0x55`) with per-key undo and full factory reset.

### Control Knob
- **Carousel Functions:** Enable or disable **System Volume**, **Media Track**, **Keyboard Brightness**, **OLED Brightness**, **Lighting Effect**, and **Custom Function** (`0x71 0x00`).
- **Custom Bindings:** Bind **Turn Up**, **Press**, and **Turn Down** to any key, media action, mouse click, or Copilot (`0x71 0x01`), with one-click reset to defaults.

### Power, Debounce & Onboard Profiles
- **Onboard Profiles:** Switch between **Profiles 1–5** and **Default** (`0x51 0x00`), matching `Fn + 1–6`.
- **Wireless Power Management:** Live battery level readout, sleep timeout (`0x51 0x38`: `1–10 min` or `Never`), low battery alert threshold (`0x51 0x3A`: `10%–50%`), and power saving mode (`0x51 0x39`: `Off`, `Lights Off`, `Dim Lights`).
- **Switch Debounce Tuning:** Tune key debounce timing from `15 ms` to `50 ms` (`0x6C`), saved directly to keyboard onboard memory.

### Desktop Integration & CLI
- **GNOME System Tray:** Closes cleanly into the top bar with quick toggles for OLED animations, clock, audio visualizer, OLED power, and RGB lighting power.
- **CLI Support:** Automate changes from scripts or shortcuts (automatically forwards to the running tray app when active):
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

---

## Updating

To update to the latest version from GitHub:

```bash
cd ~/rog-azoth-control
git pull
./install.sh
```

After updating, click **Quit** in the ROG Azoth Control tray menu and reopen the app so the updated code loads.

---

## Troubleshooting

- **"Permission needed" or "Keyboard disconnected":**
  Run `sudo ~/rog-azoth-control/data/install-udev.sh`, then unplug and replug your USB cable or wireless dongle. You can check detection from a terminal with:
  ```bash
  ~/.local/bin/azoth-control --status
  ```
- **`azoth-control: command not found`:**
  Run `~/.local/bin/azoth-control` directly, or log out and log back in so `~/.local/bin` is added to your `PATH`.
- **Tray icon does not appear on GNOME:**
  Ubuntu includes AppIndicator support out of the box. On vanilla GNOME (Fedora, Arch, Debian), install and enable the **AppIndicator and KStatusNotifierItem Support** GNOME Shell extension.
- **Audio visualizer bars are not moving:**
  Make sure audio is currently playing and `pw-record` (`pipewire-bin` / `pipewire-utils`) or `parec` is installed.
- **Custom clock styles dim and blank after ~1 minute without typing:**
  This is built-in ASUS ROG Azoth firmware OLED burn-in protection for RAM-rendered (`0x67`) graphics and applies even in wired mode. Typing any key wakes the display right back up. If you want a clock that stays visible continuously without blanking while idle, choose **Firmware Native** under **Clock Style** in the **OLED Display** tab.
- **Check the background OLED clock service:**
  ```bash
  systemctl --user status azoth-clock.service
  ```

---

## Uninstalling

To completely remove ROG Azoth Control and its `udev` rule:

```bash
systemctl --user disable --now azoth-clock.service 2>/dev/null || true
rm -f ~/.local/bin/azoth-control \
      ~/.local/share/applications/io.github.azoth_control.desktop \
      ~/.config/autostart/io.github.azoth_control.desktop \
      ~/.local/share/icons/hicolor/scalable/apps/io.github.azoth_control.svg \
      ~/.local/share/icons/hicolor/scalable/apps/io.github.azoth_control-symbolic.svg \
      ~/.config/systemd/user/azoth-clock.service
systemctl --user daemon-reload 2>/dev/null || true
sudo rm -f /etc/udev/rules.d/70-rog-azoth.rules
sudo udevadm control --reload-rules

# Optional: also delete the cloned repository and saved app settings
rm -rf ~/rog-azoth-control ~/.config/azoth-control
```

---

## Roadmap
See [ROADMAP.md](ROADMAP.md) for the full 5-phase implementation checklist (`v1.0.0` complete).

## Credits
The ASUS ROG Azoth USB HID protocol implementation is based on the reverse-engineering and protocol work in [peraltcant/omaglow](https://github.com/peraltcant/omaglow) (originally built for Arch/Hyprland).
