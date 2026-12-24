# TUF-LCD

Drive the 320×320 LCD on the **ASUS TUF GAMING LC III 360 ARGB** cooler from Linux.
It can show a system monitor, images, GIFs, videos or the song you're playing.
There is a command-line tool and a GUI to configure it.

![Dashboard, gauges, clock and music layouts](docs/layouts.png)

This is an unofficial project, not affiliated with ASUS. The USB protocol was
reverse-engineered from captures of the Windows driver.

## Requirements

- The cooler's USB cable connected. `lsusb` should list `0b05:1c7b`.
- Python 3.9 or newer, and libusb 1.0.
- Optional: `ffmpeg` for videos, `playerctl` for the playing song, Noto Sans fonts,
  and `nvidia-smi` (part of the NVIDIA driver) for NVIDIA GPU temperature and VRAM.
  AMD GPUs need nothing extra.

## Install

```bash
git clone https://github.com/BaylieBuffel/TUF-LCD.git
cd TUF-LCD
./install.sh
```

Run it as your normal user. It asks for your sudo password when it needs it.

The installer supports pacman, apt, dnf and zypper. It:

1. installs the system packages listed above (except the NVIDIA driver),
2. installs the Python packages into `.venv` inside this folder,
3. adds a udev rule so you can use the LCD without root,
4. creates `~/.config/tuf-lcd/config.json` with your font paths and CPU sensor,
5. adds the commands `tuf-lcd` and `tuf-lcd-gui`, and an application menu entry.

The commands run the code from this folder, so keep it. If you move it, run
`./install.sh` again.

| Option | Effect |
| --- | --- |
| `--autostart` | Also start the LCD at login (systemd user service) |
| `--no-gui` | Skip the GUI and its Qt dependency |
| `--no-packages` | Don't install system packages |
| `-y`, `--yes` | Don't ask before installing system packages |
| `--uninstall` | Remove what the installer created, except your config and system packages |
| `--uninstall --purge` | Remove your config too |

**Update:** run `git pull`, then `./install.sh` again. Your config is kept.

<details>
<summary>Manual install</summary>

Install Python, libusb, and any optional tools with your package manager. Then, from
this folder:

```bash
python3 -m venv .venv
```

```bash
.venv/bin/pip install -r requirements-gui.txt
```

Use `requirements.txt` instead if you don't want the GUI. Allow access to the LCD:

```bash
echo 'SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="0b05", ATTR{idProduct}=="1c7b", MODE="0660", TAG+="uaccess"' | sudo tee /etc/udev/rules.d/70-tuf-lcd.rules
```

```bash
sudo udevadm control --reload-rules && sudo udevadm trigger --subsystem-match=usb --attr-match=idVendor=0b05
```

Then use `.venv/bin/python config_gui.py` and
`.venv/bin/python tuf_lcd.py --config tuf_config.json`. Check the font paths and CPU
sensor in the config; the defaults are for Arch Linux and AMD Ryzen.

</details>

## Usage

### GUI

![Configuration window](docs/gui.png)

Open **TUF LCD** from your application menu, or run `tuf-lcd-gui`. Pick a mode, adjust
the design, and press **Launch**. If the LCD is already running with this config, such as
through `--autostart`, press **Save** instead: changes apply live.

### Custom layouts

The GUI's **Layouts** page picks what the monitor mode shows, and lets you make your own.
Press **New** for an empty screen, or copy a built-in layout and change it. Drag elements to
move them, and drag the corner to resize. **Insert** puts live values such as the time or a
temperature into a text. Edits save automatically; **Use on LCD** switches to the layout.

Each layout is a JSON file in the `layouts` folder, next to the scripts. To share one, copy
its file into another `layouts` folder. For pictures to come along, put them in that folder
too and use just the file name in the layout's `file` setting.

### Command line

| Command | Shows |
| --- | --- |
| `tuf-lcd` | Whatever your config file says |
| `tuf-lcd picture.jpg` | An image |
| `tuf-lcd anim.gif --gif` | An animated GIF |
| `tuf-lcd clip.mp4 --video` | A looping video |
| `tuf-lcd --test` | A test pattern |

Press Ctrl-C to stop. Once you pass any argument, your config file is not used unless you
add `--config FILE`. A mode set in that file stays active alongside the arguments.
`tuf-lcd --help` lists all options.

Only one program can use the LCD at a time. Stop the service before using these commands.

### Start at login

`./install.sh --autostart` sets this up. To control it:

```bash
systemctl --user status tuf-lcd
```

```bash
systemctl --user stop tuf-lcd
```

```bash
systemctl --user disable --now tuf-lcd
```

## Configuration

The config is `~/.config/tuf-lcd/config.json`. The GUI edits most of it. These settings
are only in the file:

| Setting | Values | Default |
| --- | --- | --- |
| `display.brightness` | 0–100. Dims the picture, not the backlight | `100` |
| `display.fit` | `cover` (crop), `contain` (bars), `stretch` | `cover` |

For example, add `"fit": "contain"` inside the `"display"` section.

`design.layout` is `dashboard`, `gauges`, `clock`, `music` or the name of a custom layout.
The `music` layout shows the album cover, and falls back to the clock when nothing is playing.

Changes apply as soon as you save the file, except those in the `device` section, which
need a restart.

## Troubleshooting

**`device not found`**: check that `lsusb -d 0b05:1c7b` prints a line. If it doesn't, check
the cooler's USB cable.

**`Access denied (insufficient permissions)`**: the udev rule isn't active yet. Log out and
back in, or reboot.

**`Resource busy`**: another copy is using the LCD. Run `systemctl --user stop tuf-lcd`, and
`pkill -f tuf_lcd.py` for copies started in the background.

**CPU temperature shows `—`**: set the sensor's device and label on the GUI's Monitor page.
This lists what your system has:

```bash
grep . /sys/class/hwmon/hwmon*/name /sys/class/hwmon/hwmon*/temp*_label
```

Common values are `k10temp` / `Tctl` (AMD) and `coretemp` / `Package id 0` (Intel).

**GPU temperature is missing or from the wrong GPU**: set the GPU device on the GUI's
Monitor page. `auto` uses an NVIDIA card if there is one, and otherwise the AMD GPU with the
most VRAM. Use `nvidia` or `amdgpu` to choose one. The label for `amdgpu` is normally `edge`.

**Text is tiny**: the font files weren't found. Set `monitor.font` and `monitor.font_bold`
to `.ttf` files that exist.

**Chinese, Japanese or Korean song titles show boxes**: these need the font
`/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc`, the path used by Arch's
`noto-fonts-cjk` package.

**The picture is upside down**: change the rotation on the GUI's Display page.

**The service doesn't work**: read its log:

```bash
journalctl --user -u tuf-lcd -e
```

## Files

| File | Purpose |
| --- | --- |
| `tuf_lcd.py` | Talks to the LCD and draws the frames |
| `config_gui.py` | The GUI |
| `layout_editor.py` | The GUI's layout editor |
| `layouts/` | Your custom layouts, not tracked by git |
| `tuf_config.json` | Template for new configs |
| `install.sh` | Installer and uninstaller |
