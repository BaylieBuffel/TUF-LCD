#!/usr/bin/env bash
# Installer for tuf-lcd (ASUS TUF GAMING LC III 360 ARGB LCD on Linux).
# Run it as your normal user from the cloned repository; it calls sudo itself
# for system packages and the udev rule. Safe to run again.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$REPO/.venv"
BIN_DIR="$HOME/.local/bin"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/tuf-lcd"
CONFIG="$CONFIG_DIR/config.json"
DESKTOP="${XDG_DATA_HOME:-$HOME/.local/share}/applications/tuf-lcd.desktop"
UNIT="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/tuf-lcd.service"
UDEV_RULE=/etc/udev/rules.d/70-tuf-lcd.rules
USB_VID=0b05
USB_PID=1c7b

GUI=1 PACKAGES=1 AUTOSTART=0 YES=0 UNINSTALL=0 PURGE=0

usage() {
    cat <<EOF
Usage: ./install.sh [options]

  --autostart     also start the LCD at login (systemd user service)
  --no-gui        skip the config GUI and its Qt dependency
  --no-packages   don't install system packages
  -y, --yes       don't ask before installing system packages
  --uninstall     remove everything the installer created (keeps your config)
  --purge         with --uninstall: delete your config too
  -h, --help      show this help
EOF
}

info() { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33mwarning:\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31merror:\033[0m %s\n' "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

as_root() {
    if [ "$EUID" -eq 0 ]; then "$@"; else sudo "$@"; fi
}

reload_udev() {
    have udevadm || return 0
    as_root udevadm control --reload-rules &&
        as_root udevadm trigger --subsystem-match=usb --attr-match=idVendor="$USB_VID" ||
        warn "could not reload udev rules; reboot to apply them"
}

# --- steps ------------------------------------------------------------------

install_packages() {
    local install=() required=() optional=() assume=() pkg
    if have pacman; then
        install=(pacman -S --needed); assume=(--noconfirm)
        required=(python libusb)
        optional=(noto-fonts noto-fonts-cjk playerctl)
        [ "$GUI" -eq 0 ] || optional+=(xcb-util-cursor)
    elif have apt-get; then
        install=(apt-get install); assume=(-y)
        required=(python3 python3-venv libusb-1.0-0)
        optional=(fonts-noto-core playerctl)
        [ "$GUI" -eq 0 ] || optional+=(libxcb-cursor0 libxkbcommon-x11-0 libegl1 libgl1
            libfontconfig1 libdbus-1-3 libxcb-icccm4 libxcb-keysyms1 libxcb-shape0
            libxcb-xinerama0)
        as_root apt-get update || warn "apt-get update failed; trying with the current lists"
    elif have dnf; then
        install=(dnf install); assume=(-y)
        required=(python3 libusb1)
        optional=(google-noto-sans-fonts playerctl)
        [ "$GUI" -eq 0 ] || optional+=(xcb-util-cursor mesa-libEGL)
    elif have zypper; then
        install=(zypper install); assume=(-y)
        required=(python3 libusb-1_0-0)
        optional=(google-noto-sans-fonts playerctl)
        [ "$GUI" -eq 0 ] || optional+=(libxcb-cursor0)
    else
        warn "unknown package manager: install Python 3.9+, libusb 1.0, ffmpeg, playerctl and Noto Sans yourself"
        return
    fi
    if ! have ffmpeg; then
        if have dnf; then optional+=(ffmpeg-free); else optional+=(ffmpeg); fi
    fi
    [ "$YES" -eq 0 ] || install+=("${assume[@]}")

    info "Installing system packages"
    as_root "${install[@]}" "${required[@]}" || die "could not install: ${required[*]}"
    # All at once is quicker; one by one if a name doesn't exist on this distro.
    if ! as_root "${install[@]}" "${optional[@]}"; then
        for pkg in "${optional[@]}"; do
            as_root "${install[@]}" "$pkg" || warn "optional package not installed: $pkg"
        done
    fi
}

install_venv() {
    local req="$REPO/requirements-gui.txt"
    [ "$GUI" -eq 1 ] || req="$REPO/requirements.txt"
    have python3 || die "python3 not found"
    python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || die "Python 3.9 or newer is required"
    info "Installing Python packages into $VENV"
    python3 -m venv "$VENV" || die "could not create a virtual environment (is python3-venv installed?)"
    "$VENV/bin/python" -m pip install --quiet --disable-pip-version-check -r "$req"
}

install_udev() {
    info "Allowing your user to access the LCD ($UDEV_RULE)"
    as_root mkdir -p "$(dirname "$UDEV_RULE")"
    as_root tee "$UDEV_RULE" >/dev/null <<EOF
# ASUS TUF GAMING LC III 360 ARGB LCD: access for the logged-in user
SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="$USB_VID", ATTR{idProduct}=="$USB_PID", MODE="0660", TAG+="uaccess"
EOF
    reload_udev
}

install_config() {
    if [ -e "$CONFIG" ]; then
        info "Keeping your config $CONFIG"
        return
    fi
    info "Creating $CONFIG"
    mkdir -p "$CONFIG_DIR"
    # Font paths and the CPU sensor differ between machines: fill in this one's.
    "$VENV/bin/python" - "$REPO/tuf_config.json" "$CONFIG" <<'EOF'
import glob
import json
import os
import sys

src, dst = sys.argv[1:]
with open(src) as f:
    cfg = json.load(f)
mon = cfg["monitor"]


def find_font(*names):
    for name in names:
        for root in ("/usr/share/fonts", "/usr/local/share/fonts",
                     os.path.expanduser("~/.local/share/fonts")):
            hits = sorted(glob.glob(f"{root}/**/{name}", recursive=True))
            if hits:
                return hits[0]
    return None


for key, names in (("font", ("NotoSans-Regular.ttf", "DejaVuSans.ttf")),
                   ("font_bold", ("NotoSans-Bold.ttf", "DejaVuSans-Bold.ttf"))):
    if not os.path.isfile(mon[key]):
        path = find_font(*names)
        if path:
            mon[key] = path
        else:
            print(f"warning: no font found, set monitor.{key} in {dst}", file=sys.stderr)


def read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


sensors = {(read(os.path.join(os.path.dirname(p), "name")), read(p))
           for p in glob.glob("/sys/class/hwmon/hwmon*/temp*_label")}
for device, label in (("k10temp", "Tctl"), ("k10temp", "Tdie"), ("zenpower", "Tdie"),
                      ("coretemp", "Package id 0")):
    if (device, label) in sensors:
        mon["cpu_device"], mon["cpu_label"] = device, label
        print(f"    CPU sensor: {device} / {label}")
        break
else:
    print(f"warning: CPU sensor not recognised, set monitor.cpu_device and "
          f"monitor.cpu_label in {dst}", file=sys.stderr)

with open(dst, "w") as f:
    json.dump(cfg, f, indent=2)
    f.write("\n")
EOF
}

install_launchers() {
    info "Installing commands into $BIN_DIR"
    mkdir -p "$BIN_DIR"
    {
        echo '#!/usr/bin/env bash'
        echo '# Without arguments: show what the config file says.'
        printf '[ $# -gt 0 ] || set -- --config %q\n' "$CONFIG"
        printf 'exec %q %q "$@"\n' "$VENV/bin/python" "$REPO/tuf_lcd.py"
    } >"$BIN_DIR/tuf-lcd"
    chmod +x "$BIN_DIR/tuf-lcd"

    if [ "$GUI" -eq 1 ]; then
        {
            echo '#!/usr/bin/env bash'
            printf '[ $# -gt 0 ] || set -- %q\n' "$CONFIG"
            printf 'exec %q %q "$@"\n' "$VENV/bin/python" "$REPO/config_gui.py"
        } >"$BIN_DIR/tuf-lcd-gui"
        chmod +x "$BIN_DIR/tuf-lcd-gui"
        mkdir -p "$(dirname "$DESKTOP")"
        cat >"$DESKTOP" <<EOF
[Desktop Entry]
Type=Application
Name=TUF LCD
Comment=Configure the ASUS TUF LC III 360 LCD
Exec="$BIN_DIR/tuf-lcd-gui"
Icon=preferences-desktop-display
Terminal=false
Categories=Settings;HardwareSettings;
EOF
    fi
    case ":$PATH:" in
        *":$BIN_DIR:"*) ;;
        *) warn "$BIN_DIR is not in your PATH; log in again or add it in your shell profile" ;;
    esac
}

install_service() {
    info "Enabling start at login"
    mkdir -p "$(dirname "$UNIT")"
    cat >"$UNIT" <<EOF
[Unit]
Description=ASUS TUF LC III 360 LCD

[Service]
ExecStart="$VENV/bin/python" -u "$REPO/tuf_lcd.py" --config "$CONFIG" --no-daemon
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
EOF
    if ! { systemctl --user daemon-reload && systemctl --user enable tuf-lcd.service &&
           systemctl --user restart tuf-lcd.service; }; then
        warn "could not start the service; try: systemctl --user enable --now tuf-lcd"
    fi
}

uninstall() {
    if [ -e "$UNIT" ]; then
        info "Removing the service"
        systemctl --user disable --now tuf-lcd.service || true
        rm -f "$UNIT"
        systemctl --user daemon-reload || true
    fi
    info "Removing commands and Python packages"
    rm -f "$BIN_DIR/tuf-lcd" "$BIN_DIR/tuf-lcd-gui" "$DESKTOP"
    rm -rf "$VENV"
    if [ -e "$UDEV_RULE" ]; then
        info "Removing $UDEV_RULE"
        as_root rm -f "$UDEV_RULE"
        reload_udev
    fi
    if [ "$PURGE" -eq 1 ]; then
        rm -f "$CONFIG"
        rmdir "$CONFIG_DIR" 2>/dev/null || true
    elif [ -e "$CONFIG" ]; then
        info "Kept your config: $CONFIG"
    fi
    info "Done. System packages were left installed."
}

# --- main -------------------------------------------------------------------

while [ $# -gt 0 ]; do
    case "$1" in
        --autostart)   AUTOSTART=1 ;;
        --no-gui)      GUI=0 ;;
        --no-packages) PACKAGES=0 ;;
        -y|--yes)      YES=1 ;;
        --uninstall)   UNINSTALL=1 ;;
        --purge)       PURGE=1 ;;
        -h|--help)     usage; exit 0 ;;
        *)             usage >&2; die "unknown option: $1" ;;
    esac
    shift
done

[ "$(uname -s)" = Linux ] || die "this only works on Linux"
if [ "$EUID" -eq 0 ] && [ -n "${SUDO_USER:-}" ]; then
    die "run this as your normal user, without sudo"
fi
[ "$PURGE" -eq 0 ] || [ "$UNINSTALL" -eq 1 ] || die "--purge only works with --uninstall"

if [ "$UNINSTALL" -eq 1 ]; then
    uninstall
    exit 0
fi

[ "$PACKAGES" -eq 0 ] || install_packages
install_venv
install_udev
install_config
install_launchers
[ "$AUTOSTART" -eq 0 ] || install_service

if ! grep -qsx "$USB_PID" /sys/bus/usb/devices/*/idProduct; then
    warn "LCD ($USB_VID:$USB_PID) not detected; check the cooler's internal USB cable"
fi

info "Installed."
[ "$GUI" -eq 0 ] || echo "    tuf-lcd-gui   configure and start the LCD"
echo "    tuf-lcd       run the LCD with your config"
