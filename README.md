# PiBreeze

PiBreeze is a deliberately lightweight desktop web browser for Raspberry Pi. It
uses the GTK 3 and WebKitGTK libraries already packaged for Raspberry Pi OS,
instead of bundling a second browser engine in a large application runtime.

## Features

- Tabs, address/search bar, back, forward, reload, and home/search page
- Bookmarks and a bounded, local browsing history
- Private tabs backed by an ephemeral WebKit session (not saved to history)
- Downloads to `~/Downloads`, in-page search, and per-tab zoom
- Keyboard shortcuts: `Ctrl+L`, `Ctrl+T`, `Ctrl+W`, `Ctrl+R`, `Ctrl+D`,
  `Ctrl+H`, `Ctrl+J`, `Ctrl+F`, and `Ctrl+Shift+P`
- System WebKitGTK rendering and a small Python/GTK application shell

## Install on Raspberry Pi OS

On Raspberry Pi OS Bookworm or newer, copy the `pibreeze` project directory to
your Pi (for example, with a USB drive or `scp`). In a terminal on the Pi, run:

```sh
sudo apt update
sudo apt install python3 python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1
cd /path/to/pibreeze
python3 pibreeze.py
```

If your Raspberry Pi OS repository provides WebKitGTK 4.0 rather than 4.1,
install `gir1.2-webkit2-4.0` instead. PiBreeze uses whichever version is
installed.

Once this project is published on GitHub, you can get the project directory
with `git clone https://github.com/RozodOfficial/pibreeze.git` instead.

To install the launcher for the current user from the cloned directory:

```sh
mkdir -p ~/.local/share/applications
sed "s|@APP_DIR@|$PWD|g" pibreeze.desktop.in \
  > ~/.local/share/applications/pibreeze.desktop
```

It will then appear in the desktop's Internet/Applications menu. You can also
run it directly with `python3 pibreeze.py`.

## Data and memory

Bookmarks and the most recent 500 HTTP(S) visits are stored in
`~/.config/pibreeze/browser.db`. Use **Browser menu → Clear history** to clear
history. Private tabs use an ephemeral WebKit context and are not added to that
history. Downloads are saved under `~/Downloads`.

The browser shell itself is small, but web pages still consume memory and
WebKitGTK starts web-content processes as required. A Raspberry Pi with 1 GB
RAM or more is recommended for general browsing; resource-heavy sites can still
be too demanding for older or memory-constrained models.

## Development

The address and local-store behavior can be tested without GTK:

```sh
python3 -m unittest discover -s tests
```
