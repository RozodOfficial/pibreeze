#!/usr/bin/env bash
set -euo pipefail

source_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ ! -f "$source_dir/pibreeze.py" ]]; then
    echo "Run this installer from the PiBreeze project directory." >&2
    exit 1
fi

if ! command -v apt-get >/dev/null 2>&1; then
    echo "PiBreeze's automatic installer requires Raspberry Pi OS or Debian." >&2
    exit 1
fi

if [[ "$(id -u)" -eq 0 ]]; then
    sudo_cmd=()
else
    if ! command -v sudo >/dev/null 2>&1; then
        echo "Please install sudo or run this script as root." >&2
        exit 1
    fi
    sudo_cmd=(sudo)
fi

"${sudo_cmd[@]}" apt-get update
if apt-cache show gir1.2-webkit2-4.1 >/dev/null 2>&1; then
    webkit_package=gir1.2-webkit2-4.1
elif apt-cache show gir1.2-webkit2-4.0 >/dev/null 2>&1; then
    webkit_package=gir1.2-webkit2-4.0
else
    echo "Could not find the WebKitGTK 4.1 or 4.0 package." >&2
    exit 1
fi
"${sudo_cmd[@]}" apt-get install -y \
    python3 python3-gi gir1.2-gtk-3.0 "$webkit_package"

data_home="${XDG_DATA_HOME:-"$HOME/.local/share"}"
app_dir="$data_home/pibreeze"
applications_dir="$data_home/applications"
mkdir -p "$app_dir" "$applications_dir"

if [[ "$source_dir" != "$app_dir" ]]; then
    install -m 0755 "$source_dir/pibreeze.py" "$app_dir/pibreeze.py"
    install -m 0644 "$source_dir/README.md" "$app_dir/README.md"
    if [[ -d "$source_dir/assets" ]]; then
        mkdir -p "$app_dir/assets"
        cp -R "$source_dir/assets/." "$app_dir/assets/"
    fi
fi

cat > "$applications_dir/pibreeze.desktop" <<EOF
[Desktop Entry]
Name=PiBreeze
Comment=Lightweight web browser for Raspberry Pi
Exec=python3 "$app_dir/pibreeze.py"
Icon=web-browser
Terminal=false
Type=Application
Categories=Network;WebBrowser;
StartupNotify=true
EOF

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$applications_dir"
fi

echo "PiBreeze installed. Find it in your Applications menu, or run:"
echo "  python3 \"$app_dir/pibreeze.py\""
