# PiBreeze

PiBreeze is a deliberately lightweight desktop web browser for Raspberry Pi. It
uses the GTK 3 and WebKitGTK libraries already packaged for Raspberry Pi OS,
instead of bundling a second browser engine in a large application runtime.

## Features

- Tabs, address/search bar, back, forward, reload, and home/search page
- Bookmarks and a bounded, local browsing history
- Persistent website sign-in sessions in normal tabs; private tabs use an
  ephemeral WebKit session
- A user-confirmed update check from **Browser menu → Check for updates**
- Downloads to `~/Downloads`, in-page search, and per-tab zoom
- Keyboard shortcuts: `Ctrl+L`, `Ctrl+T`, `Ctrl+W`, `Ctrl+R`, `Ctrl+D`,
  `Ctrl+H`, `Ctrl+J`, `Ctrl+F`, `Ctrl+plus/minus/0` for zoom, and
  `Ctrl+Shift+P`
- System WebKitGTK rendering and a small Python/GTK application shell

## Install on Raspberry Pi OS

Get the project directory onto your Pi (clone it while signed in, or download
the ZIP from GitHub while signed in and extract it). Then run:

```sh
cd pibreeze
bash install.sh
```

The installer installs the system dependencies, copies PiBreeze to
`~/.local/share/pibreeze`, and creates the launcher at
`~/.local/share/applications/pibreeze.desktop`. It will then appear in your
Applications menu. To start it from a terminal, run
`python3 ~/.local/share/pibreeze/pibreeze.py`.

The in-app update checker downloads only from the project's GitHub repository
over HTTPS, verifies the Git object hash and Python syntax, then asks before
replacing the installed app. The repository must be publicly accessible to the
device for update checks to work.

## Data and memory

Bookmarks and the most recent 500 HTTP(S) visits are stored in
`~/.config/pibreeze/browser.db`. Normal-tab cookies and website data are stored
in `~/.local/share/pibreeze/web-data`, so sites can keep you signed in. PiBreeze
does not save passwords. PiBreeze restricts its local browser data directories
to the current user. Use **Browser menu → Clear history** to clear history.
Private tabs use an ephemeral WebKit context; their cookies and browsing data
are not persisted. Downloads are saved under `~/Downloads`.

The browser shell itself is small, but web pages still consume memory and
WebKitGTK starts web-content processes as required. A Raspberry Pi with 1 GB
RAM or more is recommended for general browsing; resource-heavy sites can still
be too demanding for older or memory-constrained models.

## Development

The address and local-store behavior can be tested without GTK:

```sh
python3 -m unittest discover -s tests
```
