# PiBreeze

PiBreeze is a deliberately lightweight desktop web browser for Raspberry Pi. It
uses the GTK 3 and WebKitGTK libraries already packaged for Raspberry Pi OS,
instead of bundling a second browser engine in a large application runtime.

## Features

- Tabs, address/search bar, back, forward, reload, and a built-in search homepage
- A collapsible bookmarks bar with nested folders, custom names, and icon-only
  bookmarks, plus a bounded local browsing history
- Background tabs pause after three minutes to reduce memory use; click a
  paused tab to reload it, or disable automatic pausing in the menu
- Reopen the last 10 normal tabs with **Ctrl+Shift+T**; private tabs are never
  added to this list
- Optional image loading switch for slower connections and reduced data use
- Offline ad and tracker blocking, enabled by default and configurable in the browser menu
- Persistent website sign-in sessions in normal tabs; private tabs use an
  ephemeral WebKit session
- An automatic update check at startup, with confirmation before installing;
  manual checks are also available from **Browser menu → Check for updates**
- Downloads to `~/Downloads`, in-page search, and per-tab zoom
- An offline pixel-art arcade shooter at `pibreeze://game/`, with local high scores
- Keyboard shortcuts: `Ctrl+L`, `Ctrl+T`, `Ctrl+W`, `Ctrl+R`, `Ctrl+D`,
  `Ctrl+H`, `Ctrl+J`, `Ctrl+F`, `Ctrl+plus/minus/0` for zoom, and
  `Ctrl+Shift+P` for a private tab, `Ctrl+Shift+T` to reopen a closed tab,
  and `Ctrl+Tab` / `Ctrl+Shift+Tab` to cycle tabs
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
replacing the installed app. The first check starts shortly after the browser
opens. The repository must be publicly accessible to the device for update
checks to work.

The home page uses a bundled PiBreeze SVG logo. You can replace
`~/.local/share/pibreeze/assets/pibreeze-logo.svg` with your own SVG; toolbar
icons can be replaced in `~/.local/share/pibreeze/assets/icons/`. If an image
is missing, PiBreeze uses a text logo or the system's standard icons instead.
These files can be edited or replaced later without changing the Python code.

Click the bookmark toolbar button to slide the bookmarks bar open or closed.
Use the left-side **Add bookmark** and **Create bookmark folder** buttons, or
right-click the bar for the same actions. Folder menus support nested folders;
right-click a bookmark or folder to edit, rename, or remove it. Bookmark editing
lets you change its name and address, choose its folder, and hide its title so
only the saved site icon appears.

Open `pibreeze://game/` in the address bar or choose **Play Star Drifter** from
the browser menu to play the built-in offline arcade game. Move with the arrow
keys or WASD and fire with Space. The ten highest scores are saved locally;
scores from private tabs are not saved.

The built-in blocker cancels requests to a small list of known advertising and
tracking hosts. Toggle it from **Browser menu → Block ads and trackers**. It
works offline and does not use downloaded filter lists, so it is intentionally
lighter-weight and less comprehensive than a full extension-based blocker.

## Data and memory

Bookmarks and the most recent 500 HTTP(S) visits are stored in
`~/.config/pibreeze/browser.db`. Normal-tab cookies and website data are stored
in `~/.local/share/pibreeze/web-data`, so sites can keep you signed in. PiBreeze
does not save passwords. PiBreeze restricts its local browser data directories
to the current user. Use **Browser menu → Clear history** to clear history.
Private tabs use an ephemeral WebKit context; their cookies and browsing data
are not persisted. Downloads are saved under `~/Downloads`.

Background tabs are paused after three minutes by releasing their WebKit view.
Select a paused tab to reload its current page, zoom, and approximate scroll
position. This frees page-rendering memory but does not preserve unsent form
contents or the tab's back/forward stack. **Browser menu → Pause other tabs
now** pauses them immediately; uncheck **Pause background tabs** to disable
automatic pausing.

Use **Browser menu → Load images** to control images on future page loads. The
setting is enabled by default; changing it does not force a reload of the page
you are currently viewing.

The browser shell itself is small, but web pages still consume memory and
WebKitGTK starts web-content processes as required. A Raspberry Pi with 1 GB
RAM or more is recommended for general browsing; resource-heavy sites can still
be too demanding for older or memory-constrained models.

## Development

The address and local-store behavior can be tested without GTK:

```sh
python3 -m unittest discover -s tests
```
