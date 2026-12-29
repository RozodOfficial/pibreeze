#!/usr/bin/env python3
"""PiBreeze: a lightweight GTK/WebKit browser for Raspberry Pi."""

from __future__ import annotations

import base64
import binascii
import html
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote_plus, urlparse

APP_NAME = "PiBreeze"
HOME_URL = "pibreeze://home/"
GAME_URL = "pibreeze://game/"
SEARCH_URL = "https://duckduckgo.com/?q={}"
MAX_HISTORY = 500
MAX_HIGH_SCORES = 10
BACKGROUND_TAB_PAUSE_SECONDS = 180
MAX_RECENT_CLOSED_TABS = 10
AD_BLOCKED_HOSTS = frozenset(
    {
        "adnxs.com",
        "adservice.google.com",
        "ads.google.com",
        "ads.youtube.com",
        "adsrvr.org",
        "amazon-adsystem.com",
        "analytics.google.com",
        "app-measurement.com",
        "connect.facebook.net",
        "criteo.com",
        "doubleclick.net",
        "google-analytics.com",
        "googleadservices.com",
        "googlesyndication.com",
        "googletagmanager.com",
        "googletagservices.com",
        "hotjar.com",
        "hotjar.io",
        "mixpanel.com",
        "outbrain.com",
        "pixel.facebook.com",
        "quantserve.com",
        "rubiconproject.com",
        "scorecardresearch.com",
        "segment.io",
        "taboola.com",
        "track.hubspot.com",
        "tr.snapchat.com",
        "zedo.com",
    }
)
UPDATE_CONTENTS_URL = (
    "https://api.github.com/repos/RozodOfficial/pibreeze/contents/pibreeze.py?ref=main"
)


def normalize_address(value: str) -> str:
    """Turn an address-bar value into a URL or a search request."""
    value = value.strip()
    if not value:
        return HOME_URL
    if value in {HOME_URL, "pibreeze://home"}:
        return HOME_URL
    if value in {GAME_URL, "pibreeze://game"}:
        return GAME_URL
    if any(char.isspace() for char in value) or "." not in value:
        return SEARCH_URL.format(quote_plus(value))
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", value):
        value = "https://" + value
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https", "file"}:
        return SEARCH_URL.format(quote_plus(value))
    return value


def should_block_request(uri: str, enabled: bool = True) -> bool:
    """Check a request host against the small built-in ad/tracker block list."""
    if not enabled:
        return False
    try:
        hostname = (urlparse(uri).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    return any(
        hostname == blocked or hostname.endswith("." + blocked)
        for blocked in AD_BLOCKED_HOSTS
    )


def background_tab_should_pause(
    background_since: float | None, now: float, enabled: bool = True
) -> bool:
    return (
        enabled
        and background_since is not None
        and now - background_since >= BACKGROUND_TAB_PAUSE_SECONDS
    )


def remember_closed_tab(
    history: list[tuple[str, str]], uri: str, title: str
) -> None:
    history.append((uri, title))
    del history[:-MAX_RECENT_CLOSED_TABS]


def next_tab_index(current: int, count: int, direction: int = 1) -> int:
    if count <= 0:
        return -1
    return (current + direction) % count


def homepage_html(logo_path: Path, bookmarks: list[tuple[str, str]]) -> str:
    logo = ""
    if logo_path.is_file():
        logo_data = base64.b64encode(logo_path.read_bytes()).decode("ascii")
        logo = (
            f'<img class="logo" src="data:image/svg+xml;base64,{logo_data}" '
            'alt="PiBreeze logo">'
        )
    else:
        logo = '<div class="logo-fallback" aria-hidden="true">PB</div>'
    shortcut_links = "".join(
        f'<a class="shortcut" href="{html.escape(url, quote=True)}">'
        f'{html.escape(title or url)}</a>'
        for url, title in bookmarks[:8]
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PiBreeze</title>
<style>
* {{ box-sizing: border-box; }}
body {{ margin: 0; min-height: 100vh; display: grid; place-items: center;
  background: #f4f7fc; color: #1b2434; font: 16px sans-serif; }}
main {{ width: min(620px, 92vw); text-align: center; padding: 48px 20px; }}
.logo {{ width: 100px; height: 100px; }}
.logo-fallback {{ width: 100px; height: 100px; margin: auto; border-radius: 32px;
  display: grid; place-items: center; background: #3456e8; color: white;
  font-size: 34px; font-weight: 700; }}
h1 {{ margin: 20px 0 8px; font-size: 36px; letter-spacing: -1px; }}
p {{ color: #69758a; margin: 0 0 28px; }}
form {{ display: flex; gap: 8px; }}
input {{ flex: 1; min-width: 0; padding: 15px 18px; border: 1px solid #dce2ec;
  border-radius: 14px; font-size: 16px; }}
button {{ border: 0; border-radius: 14px; padding: 0 22px; color: white;
  background: #3456e8; font-size: 16px; cursor: pointer; }}
.shortcuts {{ display: flex; flex-wrap: wrap; justify-content: center; gap: 10px;
  margin-top: 28px; }}
.shortcut {{ color: #3456e8; background: white; border: 1px solid #e4e8f0;
  border-radius: 20px; padding: 9px 14px; text-decoration: none; }}
</style></head>
<body><main>{logo}<h1>PiBreeze</h1>
<p>A little breathing room on the web.</p>
<form action="https://duckduckgo.com/" method="get">
<input name="q" type="search" placeholder="Search the web" autofocus>
<button type="submit">Search</button></form>
<nav class="shortcuts" aria-label="Bookmarks">{shortcut_links}</nav>
</main></body></html>"""


def game_html(high_scores: list[int]) -> str:
    score_data = json.dumps(high_scores)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PiBreeze Arcade</title>
<style>
* {{ box-sizing: border-box; }}
body {{ margin: 0; min-height: 100vh; display: grid; place-items: center;
  background: #101528; color: #e9f2ff; font: 14px monospace; }}
main {{ text-align: center; padding: 16px; }}
h1 {{ color: #83cfff; font-size: 20px; letter-spacing: 3px; }}
canvas {{ display: block; width: min(768px, 92vw); max-height: calc(100vh - 150px);
  height: auto; margin: 12px auto; border: 3px solid #4b72c4;
  background: #080d1d; image-rendering: pixelated; image-rendering: crisp-edges; }}
canvas:focus {{ outline: 2px solid #83cfff; }}
p {{ color: #aab9dc; }}
#scores {{ color: #f6d778; }}
</style></head><body><main>
<h1>STAR DRIFTER</h1>
<canvas id="game" width="256" height="224" tabindex="0"
  aria-label="Star Drifter arcade game"></canvas>
<p>Move: arrows or WASD &nbsp; Fire: space &nbsp; Start: space</p>
<p id="scores"></p>
</main>
<script>
"use strict";
const canvas = document.getElementById("game");
const ctx = canvas.getContext("2d");
const scores = {score_data};
const scoreLine = document.getElementById("scores");
let keys = new Set(), bullets = [], enemies = [], enemyBullets = [], stars = [];
let score = 0, lives = 3, frame = 0, running = false, ended = false;
let player = {{ x: 128, y: 192 }};
for (let i = 0; i < 38; i++) stars.push({{x:(i*73)%256,y:(i*47)%224,s:1+(i%2)}});
function showScores() {{
  scoreLine.textContent = "TOP SCORES  " + (scores.length ? scores.join("  ·  ") : "—");
}}
showScores();
function pixel(x,y,color,w=1,h=1) {{
  ctx.fillStyle=color; ctx.fillRect(Math.round(x),Math.round(y),w,h);
}}
function ship(x,y,color="#72e6ff") {{
  pixel(x-2,y+3,"#3157a8",5,2); pixel(x-1,y+1,color,3,3);
  pixel(x,y-2,"#e8fbff",1,4); pixel(x-4,y+4,"#ffcb68",1,2);
  pixel(x+4,y+4,"#ffcb68",1,2);
}}
function start() {{
  score=0; lives=3; frame=0; bullets=[]; enemies=[]; enemyBullets=[];
  player={{x:128,y:192}}; running=true; ended=false;
}}
function finish() {{
  running=false; ended=true;
  scores.push(score); scores.sort((a,b)=>b-a); scores.length=Math.min(scores.length,10);
  showScores();
  if (window.webkit && window.webkit.messageHandlers &&
      window.webkit.messageHandlers.pibreezeGame) {{
    window.webkit.messageHandlers.pibreezeGame.postMessage({{type:"score",score}});
  }}
}}
function hit(ax,ay,bx,by,r=5) {{ return Math.abs(ax-bx)<r && Math.abs(ay-by)<r; }}
function draw() {{
  ctx.fillStyle="#080d1d"; ctx.fillRect(0,0,256,224);
  for (const star of stars) {{
    pixel(star.x,star.y,frame%5===0?"#8294c7":"#35446f",star.s,star.s);
    star.y=(star.y+1)%224;
  }}
  ctx.fillStyle="#cbd8ff"; ctx.font="8px monospace";
  ctx.fillText("SCORE "+String(score).padStart(6,"0"),8,12);
  ctx.fillText("LIVES "+lives,202,12);
  if (running) {{
    if (keys.has("ArrowLeft")||keys.has("a")) player.x-=2;
    if (keys.has("ArrowRight")||keys.has("d")) player.x+=2;
    if (keys.has("ArrowUp")||keys.has("w")) player.y-=2;
    if (keys.has("ArrowDown")||keys.has("s")) player.y+=2;
    player.x=Math.max(8,Math.min(248,player.x)); player.y=Math.max(26,Math.min(214,player.y));
    if (keys.has(" ") && frame%9===0) bullets.push({{x:player.x,y:player.y-5}});
    if (frame%48===0) {{
      const x=20+((frame*37)%216);
      enemies.push({{x,y:-6,phase:frame%80}});
    }}
    if (frame%72===0 && enemies.length) {{
      const target=enemies[frame%enemies.length];
      enemyBullets.push({{x:target.x,y:target.y+4}});
    }}
    for (const b of bullets) {{ b.y-=4; pixel(b.x,b.y,"#8ffff0"); }}
    bullets=bullets.filter(b=>!b.dead && b.y>16);
    for (const e of enemies) {{
      e.y+=0.65; e.x+=Math.sin((frame+e.phase)/16)*0.7;
      pixel(e.x-3,e.y-2,"#ff6389",7,2); pixel(e.x-5,e.y,"#ff6389",11,3);
      pixel(e.x-3,e.y+3,"#b73867",2,2); pixel(e.x+2,e.y+3,"#b73867",2,2);
      if (e.y>224) e.dead=true;
      if (!e.dead) for (const b of bullets) if (!b.dead && hit(e.x,e.y,b.x,b.y,7)) {{
          e.dead=true; b.dead=true; score+=100;
        }}
      if (!e.dead && hit(e.x,e.y,player.x,player.y,8)) {{
        e.dead=true; lives--;
      }}
    }}
    enemies=enemies.filter(e=>!e.dead);
    for (const b of enemyBullets) {{
      b.y+=2; pixel(b.x,b.y,"#ffcf6e",2,3);
      if (hit(b.x,b.y,player.x,player.y,6)) {{ b.dead=true; lives--; }}
    }}
    enemyBullets=enemyBullets.filter(b=>!b.dead && b.y<230);
    if (lives<=0) finish();
    ship(player.x,player.y);
  }} else {{
    ctx.textAlign="center"; ctx.fillStyle="#eff7ff"; ctx.font="bold 12px monospace";
    ctx.fillText(ended?"FLIGHT OVER":"STAR DRIFTER",128,96);
    ctx.fillStyle="#83cfff"; ctx.font="9px monospace";
    ctx.fillText(ended?"PRESS SPACE TO FLY AGAIN":"PRESS SPACE TO START",128,116);
    ctx.textAlign="left";
  }}
  frame++;
  requestAnimationFrame(draw);
}}
window.addEventListener("keydown",event=>{{
  if (["ArrowLeft","ArrowRight","ArrowUp","ArrowDown"," "].includes(event.key)) event.preventDefault();
  keys.add(event.key);
  if (event.key===" " && !running) start();
}});
window.addEventListener("keyup",event=>keys.delete(event.key));
canvas.addEventListener("pointermove",event=>{{
  if (!running) return;
  const box=canvas.getBoundingClientRect();
  player.x=(event.clientX-box.left)*256/box.width;
  player.y=(event.clientY-box.top)*224/box.height;
}});
canvas.addEventListener("pointerdown",()=>canvas.focus());
draw();
</script></body></html>"""


def browser_storage_paths() -> tuple[Path, Path]:
    data_root = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    cache_root = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return (
        data_root / "pibreeze" / "web-data",
        cache_root / "pibreeze" / "web-cache",
    )


def create_website_data_manager(webkit, data_dir: Path, cache_dir: Path):
    return webkit.WebsiteDataManager(
        base_data_directory=str(data_dir),
        base_cache_directory=str(cache_dir),
    )


def decode_update_response(response: dict) -> tuple[str, bytes]:
    if response.get("type") != "file" or response.get("encoding") != "base64":
        raise ValueError("GitHub did not return the PiBreeze source file.")
    source = base64.b64decode("".join(response["content"].split()), validate=True)
    blob = b"blob " + str(len(source)).encode("ascii") + b"\0" + source
    source_sha = hashlib.sha1(blob).hexdigest()
    if source_sha != response.get("sha"):
        raise ValueError("The downloaded update failed its integrity check.")
    compile(source.decode("utf-8"), "pibreeze.py", "exec")
    return source_sha, source


def fetch_latest_app_source() -> tuple[str, bytes]:
    request = urllib.request.Request(
        UPDATE_CONTENTS_URL,
        headers={
            "Accept": "application/vnd.github+json",
            "Cache-Control": "no-cache",
            "User-Agent": "PiBreeze",
        },
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        payload = json.load(response)
    return decode_update_response(payload)


def install_app_source(destination: Path, source: bytes) -> None:
    compile(source.decode("utf-8"), str(destination), "exec")
    mode = destination.stat().st_mode & 0o777 if destination.exists() else 0o755
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=destination.parent, prefix=".pibreeze-update-", delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(source)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.chmod(temporary_path, mode)
        os.replace(temporary_path, destination)
    finally:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()


class BrowserStore:
    """Small SQLite store for bookmarks and a bounded browsing history."""

    def __init__(self, path: Path | None = None) -> None:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
        self.path = path or base / "pibreeze" / "browser.db"
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.path.parent, 0o700)
        self.db = sqlite3.connect(self.path)
        self.db.execute("PRAGMA foreign_keys = ON")
        os.chmod(self.path, 0o600)
        bookmark_items_preexisting = self.db.execute(
            "SELECT 1 FROM sqlite_master "
            "WHERE type = 'table' AND name = 'bookmark_items'"
        ).fetchone() is not None
        legacy_bookmarks_exist = self.db.execute(
            "SELECT 1 FROM sqlite_master "
            "WHERE type = 'table' AND name = 'bookmarks'"
        ).fetchone() is not None
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS bookmark_items ("
            "id INTEGER PRIMARY KEY, "
            "parent_id INTEGER REFERENCES bookmark_items(id) ON DELETE CASCADE, "
            "kind TEXT NOT NULL CHECK (kind IN ('folder', 'bookmark')), "
            "title TEXT NOT NULL, url TEXT, icon_only INTEGER NOT NULL DEFAULT 0, "
            "icon BLOB, "
            "CHECK ((kind = 'folder' AND url IS NULL) OR "
            "(kind = 'bookmark' AND url IS NOT NULL)))"
        )
        if legacy_bookmarks_exist and not bookmark_items_preexisting:
            self.db.execute(
                "INSERT INTO bookmark_items (kind, title, url) "
                "SELECT 'bookmark', title, url FROM bookmarks"
            )
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS history "
            "(id INTEGER PRIMARY KEY, url TEXT NOT NULL, title TEXT NOT NULL, "
            "visited_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
        )
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS settings "
            "(key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS high_scores "
            "(id INTEGER PRIMARY KEY, score INTEGER NOT NULL CHECK (score >= 0), "
            "achieved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
        )
        self.db.commit()

    def add_visit(self, url: str, title: str) -> None:
        if url.startswith(("http://", "https://")):
            self.db.execute(
                "INSERT INTO history (url, title) VALUES (?, ?)",
                (url, title or url),
            )
            self.db.execute(
                "DELETE FROM history WHERE id NOT IN "
                "(SELECT id FROM history ORDER BY id DESC LIMIT ?)",
                (MAX_HISTORY,),
            )
            self.db.commit()

    def bookmarks(self) -> list[tuple[str, str]]:
        return self.db.execute(
            "SELECT url, title FROM bookmark_items "
            "WHERE kind = 'bookmark' ORDER BY title COLLATE NOCASE"
        ).fetchall()

    def is_bookmarked(self, url: str) -> bool:
        return self.db.execute(
            "SELECT 1 FROM bookmark_items "
            "WHERE kind = 'bookmark' AND url = ? LIMIT 1", (url,)
        ).fetchone() is not None

    def toggle_bookmark(self, url: str, title: str) -> bool:
        if self.is_bookmarked(url):
            self.db.execute(
                "DELETE FROM bookmark_items WHERE kind = 'bookmark' AND url = ?",
                (url,),
            )
            saved = False
        else:
            self.add_bookmark(url, title or url)
            saved = True
        self.db.commit()
        return saved

    def bookmark_items(self, parent_id: int | None = None) -> list[tuple]:
        return self.db.execute(
            "SELECT id, parent_id, kind, title, url, icon_only, icon "
            "FROM bookmark_items WHERE parent_id IS ? "
            "ORDER BY kind = 'bookmark', title COLLATE NOCASE",
            (parent_id,),
        ).fetchall()

    def bookmark_folders(self) -> list[tuple[int | None, str]]:
        folders: list[tuple[int | None, str]] = [(None, "Bookmarks")]

        def visit(parent_id: int | None, prefix: str) -> None:
            children = self.db.execute(
                "SELECT id, title FROM bookmark_items "
                "WHERE kind = 'folder' AND parent_id IS ? "
                "ORDER BY title COLLATE NOCASE",
                (parent_id,),
            ).fetchall()
            for item_id, title in children:
                path = f"{prefix} / {title}" if prefix else title
                folders.append((item_id, path))
                visit(item_id, path)

        visit(None, "")
        return folders

    def _validate_bookmark_parent(self, parent_id: int | None) -> None:
        if parent_id is not None and self.db.execute(
            "SELECT 1 FROM bookmark_items WHERE id = ? AND kind = 'folder'",
            (parent_id,),
        ).fetchone() is None:
            raise ValueError("Bookmarks can only be placed inside a folder.")

    def add_bookmark(
        self,
        url: str,
        title: str,
        parent_id: int | None = None,
        icon_only: bool = False,
        icon: bytes | None = None,
    ) -> int:
        self._validate_bookmark_parent(parent_id)
        cursor = self.db.execute(
            "INSERT INTO bookmark_items "
            "(parent_id, kind, title, url, icon_only, icon) "
            "VALUES (?, 'bookmark', ?, ?, ?, ?)",
            (parent_id, title or url, url, int(icon_only), icon),
        )
        self.db.commit()
        return cursor.lastrowid

    def add_bookmark_folder(
        self, title: str, parent_id: int | None = None
    ) -> int:
        self._validate_bookmark_parent(parent_id)
        cursor = self.db.execute(
            "INSERT INTO bookmark_items (parent_id, kind, title) "
            "VALUES (?, 'folder', ?)",
            (parent_id, title),
        )
        self.db.commit()
        return cursor.lastrowid

    def update_bookmark(
        self,
        item_id: int,
        title: str,
        url: str,
        parent_id: int | None,
        icon_only: bool,
    ) -> None:
        self._validate_bookmark_parent(parent_id)
        self.db.execute(
            "UPDATE bookmark_items SET title = ?, url = ?, parent_id = ?, icon_only = ? "
            "WHERE id = ? AND kind = 'bookmark'",
            (title, url, parent_id, int(icon_only), item_id),
        )
        self.db.commit()

    def rename_bookmark_folder(self, item_id: int, title: str) -> None:
        self.db.execute(
            "UPDATE bookmark_items SET title = ? WHERE id = ? AND kind = 'folder'",
            (title, item_id),
        )
        self.db.commit()

    def delete_bookmark_item(self, item_id: int) -> None:
        self.db.execute("DELETE FROM bookmark_items WHERE id = ?", (item_id,))
        self.db.commit()

    def recent_history(self, limit: int = 100) -> list[tuple[str, str]]:
        return self.db.execute(
            "SELECT url, title FROM history ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()

    def clear_history(self) -> None:
        self.db.execute("DELETE FROM history")
        self.db.commit()

    def get_setting(self, key: str, default: str = "") -> str:
        row = self.db.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        return row[0] if row else default

    def set_setting(self, key: str, value: str) -> None:
        self.db.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        self.db.commit()

    def recent_high_scores(self) -> list[int]:
        rows = self.db.execute(
            "SELECT score FROM high_scores ORDER BY score DESC, id ASC LIMIT ?",
            (MAX_HIGH_SCORES,),
        ).fetchall()
        return [row[0] for row in rows]

    def add_high_score(self, score: int) -> None:
        if type(score) is not int or score < 0:
            raise ValueError("High scores must be non-negative integers.")
        self.db.execute("INSERT INTO high_scores (score) VALUES (?)", (score,))
        self.db.execute(
            "DELETE FROM high_scores WHERE id NOT IN "
            "(SELECT id FROM high_scores ORDER BY score DESC, id ASC LIMIT ?)",
            (MAX_HIGH_SCORES,),
        )
        self.db.commit()


def main() -> int:
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        try:
            gi.require_version("WebKit2", "4.1")
        except ValueError:
            gi.require_version("WebKit2", "4.0")
        from gi.repository import GdkPixbuf, Gio, GLib, Gtk, WebKit2
    except (ImportError, ValueError) as exc:
        print(
            "PiBreeze needs GTK 3 and WebKitGTK 4.1. On Raspberry Pi OS, run:\n"
            "  sudo apt install python3-gi gir1.2-gtk-3.0 "
            "gir1.2-webkit2-4.1\n\n"
            f"Details: {exc}",
            file=sys.stderr,
        )
        return 1

    class PiBreeze(Gtk.Application):
        def __init__(self) -> None:
            super().__init__(
                application_id="org.pibreeze.Browser",
                flags=Gio.ApplicationFlags.HANDLES_OPEN,
            )
            self.store = BrowserStore()
            self.window = None
            data_dir, cache_dir = browser_storage_paths()
            for directory in (data_dir, cache_dir):
                directory.mkdir(parents=True, exist_ok=True, mode=0o700)
                os.chmod(directory, 0o700)
            self.website_data_manager = create_website_data_manager(
                WebKit2, data_dir, cache_dir
            )
            self.context = WebKit2.WebContext.new_with_website_data_manager(
                self.website_data_manager
            )
            self.context.set_cache_model(WebKit2.CacheModel.DOCUMENT_VIEWER)
            self.context.connect("download-started", self.on_download_started)
            self.downloads: list[tuple[str, str]] = []
            self.download_entries: dict[int, int] = {}
            self.block_ads = self.store.get_setting("block_ads", "1") == "1"
            self.pause_background_tabs_enabled = (
                self.store.get_setting("pause_background_tabs", "1") == "1"
            )
            self.load_images = self.store.get_setting("load_images", "1") == "1"
            self.closed_tabs: list[tuple[str, str]] = []
            self.auto_update_scheduled = False
            self.tab_pause_scheduled = False

        def do_activate(self) -> None:
            if self.window is None:
                self.build_window()
            self.window.show_all()
            self.window.present()
            if not self.auto_update_scheduled:
                self.auto_update_scheduled = True
                GLib.timeout_add_seconds(
                    8, lambda: self.check_for_updates(automatic=True)
                )
            if not self.tab_pause_scheduled:
                self.tab_pause_scheduled = True
                GLib.timeout_add_seconds(30, self.pause_idle_tabs)

        def do_open(self, files, _hint) -> None:
            self.do_activate()
            for file in files:
                self.new_tab(file.get_uri())

        def build_window(self) -> None:
            self.window = Gtk.ApplicationWindow(application=self)
            self.window.set_title(APP_NAME)
            self.window.set_default_size(1120, 760)
            logo_path = Path(__file__).resolve().parent / "assets" / "pibreeze-logo.svg"
            if logo_path.is_file():
                self.window.set_icon_from_file(str(logo_path))
            else:
                self.window.set_icon_name("web-browser")
            self.window.connect("key-press-event", self.on_key_press)

            outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            self.window.add(outer)

            self.toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            self.toolbar.set_name("toolbar")
            self.toolbar.set_border_width(10)
            outer.pack_start(self.toolbar, False, False, 0)

            self.back_button = self.tool_button(
                "go-previous-symbolic", "Back", self.go_back, "back.svg"
            )
            self.forward_button = self.tool_button(
                "go-next-symbolic", "Forward", self.go_forward, "forward.svg"
            )
            self.reload_button = self.tool_button(
                "view-refresh-symbolic", "Reload", self.reload_page, "reload.svg"
            )
            self.home_button = self.tool_button(
                "go-home-symbolic", "Home", self.go_home, "home.svg"
            )
            for button in (
                self.back_button,
                self.forward_button,
                self.reload_button,
                self.home_button,
            ):
                self.toolbar.pack_start(button, False, False, 0)

            self.address = Gtk.Entry()
            self.address.set_name("address")
            self.address.set_placeholder_text("Search or enter a website")
            self.address.set_icon_from_icon_name(
                Gtk.EntryIconPosition.PRIMARY, "system-search-symbolic"
            )
            self.address.connect("activate", self.navigate_from_entry)
            self.toolbar.pack_start(self.address, True, True, 4)

            self.bookmark_button = self.tool_button(
                "starred-symbolic",
                "Show bookmarks",
                self.toggle_bookmarks_bar,
                "bookmark.svg",
            )
            self.toolbar.pack_start(self.bookmark_button, False, False, 0)
            self.toolbar.pack_start(
                self.tool_button(
                    "list-add-symbolic", "New tab", self.new_tab, "new-tab.svg"
                ),
                False,
                False,
                0,
            )

            self.menu_button = Gtk.MenuButton()
            self.menu_button.set_image(
                self.icon_image("menu.svg", "open-menu-symbolic")
            )
            self.menu_button.set_tooltip_text("Browser menu")
            self.menu_button.set_popover(self.make_menu())
            self.toolbar.pack_start(self.menu_button, False, False, 0)

            self.bookmark_revealer = Gtk.Revealer()
            self.bookmark_revealer.set_transition_type(
                Gtk.RevealerTransitionType.SLIDE_DOWN
            )
            self.bookmark_revealer.set_transition_duration(180)
            bookmark_bar = Gtk.Box(
                orientation=Gtk.Orientation.HORIZONTAL, spacing=6
            )
            bookmark_bar.set_border_width(5)
            bookmark_bar.set_name("bookmark-bar")
            self.add_bookmark_button = Gtk.Button()
            self.add_bookmark_button.set_relief(Gtk.ReliefStyle.NONE)
            self.add_bookmark_button.set_image(
                Gtk.Image.new_from_icon_name("list-add-symbolic", Gtk.IconSize.BUTTON)
            )
            self.add_bookmark_button.set_tooltip_text("Add bookmark")
            self.add_bookmark_button.connect(
                "clicked", lambda _button: self.show_add_bookmark()
            )
            bookmark_bar.pack_start(
                self.add_bookmark_button, False, False, 0
            )
            self.add_folder_button = Gtk.Button()
            self.add_folder_button.set_relief(Gtk.ReliefStyle.NONE)
            self.add_folder_button.set_image(
                Gtk.Image.new_from_icon_name("folder-new-symbolic", Gtk.IconSize.BUTTON)
            )
            self.add_folder_button.set_tooltip_text("Create bookmark folder")
            self.add_folder_button.connect(
                "clicked", lambda _button: self.show_add_folder(None)
            )
            bookmark_bar.pack_start(self.add_folder_button, False, False, 0)
            scroll = Gtk.ScrolledWindow()
            scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
            self.bookmark_bar_items = Gtk.Box(
                orientation=Gtk.Orientation.HORIZONTAL, spacing=4
            )
            scroll.add(self.bookmark_bar_items)
            bookmark_bar.pack_start(scroll, True, True, 0)
            bookmark_bar_event_box = Gtk.EventBox()
            bookmark_bar_event_box.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
            bookmark_bar_event_box.add(bookmark_bar)
            bookmark_bar_event_box.connect(
                "button-press-event", self.on_bookmark_bar_button_press
            )
            self.bookmark_revealer.add(bookmark_bar_event_box)
            outer.pack_start(self.bookmark_revealer, False, False, 0)

            self.notebook = Gtk.Notebook()
            self.notebook.set_name("tabs")
            self.notebook.set_scrollable(True)
            self.notebook.set_show_border(False)
            self.notebook.connect("switch-page", self.on_switch_page)
            self.notebook.connect("page-removed", self.on_page_removed)
            self.notebook.connect("size-allocate", self.on_tabs_size_allocate)
            outer.pack_start(self.notebook, True, True, 0)

            self.status = Gtk.Label()
            self.status.set_name("status")
            self.status.set_xalign(0)
            self.status.set_margin_top(4)
            self.status.set_margin_bottom(4)
            self.status.set_margin_start(4)
            self.status.set_margin_end(4)
            outer.pack_start(self.status, False, False, 0)
            self.install_style()
            self.rebuild_bookmark_bar()
            self.new_tab(HOME_URL)

        def install_style(self) -> None:
            css = b"""
                window { background: #f5f7fb; }
                #toolbar { background: #ffffff; border-bottom: 1px solid #e4e8f0; }
                #address {
                    min-height: 34px; padding: 0 12px; border-radius: 10px;
                    border: 1px solid #dce2ec; background: #f6f8fb;
                    color: #1b2434; font-size: 11pt;
                }
                #address:focus { border-color: #6487e8; background: #ffffff; }
                #status { color: #718096; background: #ffffff; font-size: 9pt; }
                #bookmark-bar {
                    background: #f8faff; border-bottom: 1px solid #e4e8f0;
                }
                notebook header { background: #f5f7fb; }
                notebook tab { padding: 7px 12px; }
                #tabs .paused-tab {
                    border: 2px solid #3456e8; border-radius: 6px;
                }
            """
            provider = Gtk.CssProvider()
            provider.load_from_data(css)
            Gtk.StyleContext.add_provider_for_screen(
                self.window.get_screen(),
                provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )

        def icon_image(self, asset: str, fallback: str) -> Gtk.Image:
            path = Path(__file__).resolve().parent / "assets" / "icons" / asset
            if path.is_file():
                return Gtk.Image.new_from_file(str(path))
            return Gtk.Image.new_from_icon_name(fallback, Gtk.IconSize.BUTTON)

        def tool_button(
            self, icon: str, tooltip: str, callback, asset: str | None = None
        ) -> Gtk.Button:
            button = Gtk.Button()
            button.set_relief(Gtk.ReliefStyle.NONE)
            button.set_image(
                self.icon_image(asset, icon)
                if asset
                else Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON)
            )
            button.set_tooltip_text(tooltip)
            button.connect("clicked", lambda _button: callback())
            return button

        def menu_item(self, box: Gtk.Box, label: str, callback) -> Gtk.ModelButton:
            button = Gtk.ModelButton()
            button.set_property("text", label)
            button.connect("clicked", lambda *_args: callback())
            box.pack_start(button, False, False, 0)
            return button

        def make_menu(self) -> Gtk.Popover:
            popover = Gtk.Popover()
            scroll = Gtk.ScrolledWindow()
            scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            scroll.set_max_content_height(420)
            scroll.set_propagate_natural_height(True)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            box.set_border_width(8)
            scroll.add(box)
            popover.add(scroll)
            for label, action in (
                ("Bookmarks", self.show_bookmarks),
                ("History", self.show_history),
                ("Downloads", self.show_downloads),
                ("Play Star Drifter", lambda: self.open_in_current(GAME_URL)),
                ("Find in page", self.show_find),
                ("Zoom in", lambda: self.change_zoom(0.1)),
                ("Zoom out", lambda: self.change_zoom(-0.1)),
                ("Reset zoom", lambda: self.set_zoom(1.0)),
                ("Clear history", self.clear_history),
                ("Check for updates", self.check_for_updates),
                ("New private tab", lambda: self.new_tab(HOME_URL, private=True)),
                ("About PiBreeze", self.show_about),
            ):
                self.menu_item(box, label, action)
            self.reopen_tab_item = self.menu_item(
                box, "Reopen closed tab", self.reopen_closed_tab
            )
            self.reopen_tab_item.set_sensitive(bool(self.closed_tabs))
            ad_block_item = Gtk.CheckMenuItem(label="Block ads and trackers")
            ad_block_item.set_active(self.block_ads)
            ad_block_item.connect("toggled", self.on_ad_block_toggled)
            box.pack_start(ad_block_item, False, False, 0)
            pause_tabs_item = Gtk.CheckMenuItem(label="Pause background tabs")
            pause_tabs_item.set_active(self.pause_background_tabs_enabled)
            pause_tabs_item.connect("toggled", self.on_pause_tabs_toggled)
            box.pack_start(pause_tabs_item, False, False, 0)
            self.menu_item(box, "Pause other tabs now", self.pause_other_tabs)
            images_item = Gtk.CheckMenuItem(label="Load images")
            images_item.set_active(self.load_images)
            images_item.connect("toggled", self.on_load_images_toggled)
            box.pack_start(images_item, False, False, 0)
            return popover

        def on_bookmark_bar_button_press(self, _widget, event) -> bool:
            if event.button != 3:
                return False
            menu = Gtk.Menu()
            add_bookmark = Gtk.MenuItem(label="Add bookmark…")
            add_bookmark.connect(
                "activate", lambda _item: self.show_add_bookmark()
            )
            create_folder = Gtk.MenuItem(label="Create folder…")
            create_folder.connect(
                "activate", lambda _item: self.show_add_folder(None)
            )
            menu.append(add_bookmark)
            menu.append(create_folder)
            menu.show_all()
            menu.popup_at_pointer(event)
            return True

        def folder_combo(self, selected_id: int | None = None):
            combo = Gtk.ComboBoxText()
            folders = self.store.bookmark_folders()
            for folder_id, path in folders:
                combo.append(str(folder_id) if folder_id is not None else "", path)
            combo.set_active_id(
                str(selected_id) if selected_id is not None else ""
            )
            return combo

        def show_add_bookmark(self, item: tuple | None = None) -> None:
            view = self.current_view()
            current_uri = (
                view.get_uri() if view else None
            ) or (item[4] if item else "")
            current_title = (
                (view.get_title() or current_uri)
                if view and not item
                else item[3] if item else current_uri
            )
            dialog = Gtk.Dialog(
                title="Edit bookmark" if item else "Add bookmark",
                transient_for=self.window,
                modal=True,
            )
            dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
            dialog.add_button("Save", Gtk.ResponseType.OK)
            dialog.set_default_size(440, -1)
            grid = Gtk.Grid(column_spacing=10, row_spacing=8, margin=12)
            title_entry = Gtk.Entry(text=current_title or "")
            url_entry = Gtk.Entry(text=current_uri or "")
            icon_only = Gtk.CheckButton(label="Show icon only in the bookmarks bar")
            folder = self.folder_combo(item[1] if item else None)
            for row, label, widget in (
                (0, "Name", title_entry),
                (1, "Address", url_entry),
                (2, "Folder", folder),
            ):
                grid.attach(Gtk.Label(label=label, xalign=0), 0, row, 1, 1)
                grid.attach(widget, 1, row, 1, 1)
            icon_only.set_active(bool(item[5]) if item else False)
            grid.attach(icon_only, 0, 3, 2, 1)
            dialog.get_content_area().pack_start(grid, True, True, 0)
            dialog.show_all()
            if dialog.run() == Gtk.ResponseType.OK:
                title = title_entry.get_text().strip()
                address = normalize_address(url_entry.get_text())
                if not title or not address:
                    self.show_error("A bookmark needs both a name and an address.")
                else:
                    parent_id = int(folder.get_active_id()) if folder.get_active_id() else None
                    icon = item[6] if item else self.current_favicon()
                    if item:
                        self.store.update_bookmark(
                            item[0], title, address, parent_id,
                            icon_only.get_active(),
                        )
                    else:
                        self.store.add_bookmark(
                            address, title, parent_id, icon_only.get_active(), icon
                        )
                    self.rebuild_bookmark_bar()
                    self.status.set_text("Bookmark saved")
            dialog.destroy()

        def current_favicon(self) -> bytes | None:
            view = self.current_view()
            pixbuf = view.get_favicon() if view else None
            if not pixbuf:
                return None
            result = pixbuf.save_to_bufferv("png", [], [])
            if not result[0]:
                return None
            return bytes(result[1])

        def bookmark_image(self, icon: bytes | None) -> Gtk.Image:
            if icon:
                loader = GdkPixbuf.PixbufLoader.new_with_type("png")
                loader.write(icon)
                loader.close()
                pixbuf = loader.get_pixbuf()
                if pixbuf:
                    scaled = pixbuf.scale_simple(
                        16, 16, GdkPixbuf.InterpType.BILINEAR
                    )
                    return Gtk.Image.new_from_pixbuf(scaled)
            return Gtk.Image.new_from_icon_name(
                "web-browser-symbolic", Gtk.IconSize.MENU
            )

        def bookmark_button_for(self, item: tuple) -> Gtk.Button:
            button = Gtk.Button()
            button.set_relief(Gtk.ReliefStyle.NONE)
            button.set_image(self.bookmark_image(item[6]))
            if not item[5]:
                button.set_label(item[3])
                button.set_always_show_image(True)
            button.set_tooltip_text(f"{item[3]}\n{item[4]}")
            button.connect(
                "clicked", lambda _button, uri=item[4]: self.open_in_current(uri)
            )
            manage = Gtk.Menu()
            edit = Gtk.MenuItem(label="Edit bookmark…")
            edit.connect("activate", lambda _menu_item, saved=item: self.show_add_bookmark(saved))
            remove = Gtk.MenuItem(label="Remove bookmark")
            remove.connect("activate", lambda _menu_item, item_id=item[0]: self.remove_bookmark(item_id))
            manage.append(edit)
            manage.append(remove)
            button.connect("button-press-event", self.show_item_context_menu, manage)
            return button

        def bookmark_menu(self, parent_id: int | None = None):
            menu = Gtk.Menu()
            for item in self.store.bookmark_items(parent_id):
                if item[2] == "folder":
                    entry = Gtk.ImageMenuItem()
                    entry.set_label(item[3])
                    entry.set_image(
                        Gtk.Image.new_from_icon_name(
                            "folder-symbolic", Gtk.IconSize.MENU
                        )
                    )
                    entry.set_always_show_image(True)
                    entry.set_submenu(self.bookmark_menu(item[0]))
                    folder_menu = entry.get_submenu()
                    folder_menu.append(Gtk.SeparatorMenuItem())
                    self.append_folder_actions(folder_menu, item[0])
                else:
                    entry = Gtk.ImageMenuItem()
                    entry.set_label(item[3])
                    entry.set_image(self.bookmark_image(item[6]))
                    entry.set_always_show_image(True)
                    entry.connect(
                        "activate",
                        lambda _menu_item, uri=item[4]: self.open_in_current(uri),
                    )
                    actions = Gtk.Menu()
                    edit = Gtk.MenuItem(label="Edit bookmark…")
                    edit.connect(
                        "activate",
                        lambda _menu_item, saved=item: self.show_add_bookmark(saved),
                    )
                    remove = Gtk.MenuItem(label="Remove bookmark")
                    remove.connect(
                        "activate",
                        lambda _menu_item, item_id=item[0]: self.remove_bookmark(item_id),
                    )
                    actions.append(edit)
                    actions.append(remove)
                    entry.connect(
                        "button-press-event",
                        self.show_item_context_menu,
                        actions,
                    )
                menu.append(entry)
            return menu

        def append_folder_actions(self, menu, folder_id: int) -> None:
            add = Gtk.MenuItem(label="New subfolder…")
            add.connect(
                "activate",
                lambda _menu_item, parent_id=folder_id: self.show_add_folder(parent_id),
            )
            rename = Gtk.MenuItem(label="Rename folder…")
            rename.connect(
                "activate",
                lambda _menu_item, parent_id=folder_id: self.rename_folder(parent_id),
            )
            remove = Gtk.MenuItem(label="Delete folder")
            remove.connect(
                "activate",
                lambda _menu_item, parent_id=folder_id: self.remove_bookmark(parent_id),
            )
            for entry in (add, rename, remove):
                menu.append(entry)

        def show_item_context_menu(self, _widget, event, menu) -> bool:
            if event.button == 3:
                menu.show_all()
                menu.popup_at_pointer(event)
                return True
            return False

        def rebuild_bookmark_bar(self) -> None:
            for child in self.bookmark_bar_items.get_children():
                self.bookmark_bar_items.remove(child)
                child.destroy()
            for item in self.store.bookmark_items():
                if item[2] == "folder":
                    button = Gtk.MenuButton()
                    button.set_relief(Gtk.ReliefStyle.NONE)
                    button.set_label(item[3])
                    button.set_image(
                        Gtk.Image.new_from_icon_name(
                            "folder-symbolic", Gtk.IconSize.MENU
                        )
                    )
                    button.set_always_show_image(True)
                    button.set_tooltip_text(item[3])
                    button.set_popup(self.bookmark_menu(item[0]))
                    context = Gtk.Menu()
                    self.append_folder_actions(context, item[0])
                    button.connect(
                        "button-press-event",
                        self.show_item_context_menu,
                        context,
                    )
                else:
                    button = self.bookmark_button_for(item)
                self.bookmark_bar_items.pack_start(button, False, False, 0)
            self.bookmark_bar_items.show_all()

        def toggle_bookmarks_bar(self) -> None:
            visible = not self.bookmark_revealer.get_reveal_child()
            self.bookmark_revealer.set_reveal_child(visible)

        def remove_bookmark(self, item_id: int) -> None:
            self.store.delete_bookmark_item(item_id)
            self.rebuild_bookmark_bar()
            self.status.set_text("Bookmark or folder removed")

        def show_add_folder(self, parent_id: int | None) -> None:
            dialog = Gtk.Dialog(
                title="New bookmark folder",
                transient_for=self.window,
                modal=True,
            )
            dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
            dialog.add_button("Create", Gtk.ResponseType.OK)
            grid = Gtk.Grid(column_spacing=10, row_spacing=8, margin=12)
            name = Gtk.Entry()
            name.set_placeholder_text("Folder name")
            folder = self.folder_combo(parent_id)
            grid.attach(Gtk.Label(label="Name", xalign=0), 0, 0, 1, 1)
            grid.attach(name, 1, 0, 1, 1)
            grid.attach(Gtk.Label(label="Inside", xalign=0), 0, 1, 1, 1)
            grid.attach(folder, 1, 1, 1, 1)
            dialog.get_content_area().pack_start(grid, True, True, 0)
            dialog.show_all()
            if dialog.run() == Gtk.ResponseType.OK:
                title = name.get_text().strip()
                if title:
                    selected = folder.get_active_id()
                    self.store.add_bookmark_folder(
                        title, int(selected) if selected else None
                    )
                    self.rebuild_bookmark_bar()
                    self.status.set_text("Bookmark folder created")
                else:
                    self.show_error("A folder needs a name.")
            dialog.destroy()

        def rename_folder(self, folder_id: int) -> None:
            row = self.store.db.execute(
                "SELECT title FROM bookmark_items WHERE id = ? AND kind = 'folder'",
                (folder_id,),
            ).fetchone()
            if not row:
                return
            dialog = Gtk.Dialog(
                title="Rename bookmark folder",
                transient_for=self.window,
                modal=True,
            )
            dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
            dialog.add_button("Save", Gtk.ResponseType.OK)
            entry = Gtk.Entry(text=row[0])
            entry.set_margin_start(12)
            entry.set_margin_end(12)
            entry.set_margin_top(12)
            entry.set_margin_bottom(12)
            dialog.get_content_area().pack_start(entry, True, True, 0)
            dialog.show_all()
            if dialog.run() == Gtk.ResponseType.OK:
                title = entry.get_text().strip()
                if title:
                    self.store.rename_bookmark_folder(folder_id, title)
                    self.rebuild_bookmark_bar()
                else:
                    self.show_error("A folder needs a name.")
            dialog.destroy()

        def show_error(self, message: str) -> None:
            dialog = Gtk.MessageDialog(
                transient_for=self.window,
                modal=True,
                message_type=Gtk.MessageType.ERROR,
                buttons=Gtk.ButtonsType.OK,
                text=message,
            )
            dialog.run()
            dialog.destroy()

        def check_for_updates(self, automatic: bool = False) -> bool:
            if not automatic:
                self.status.set_text("Checking for updates…")

            def worker() -> None:
                try:
                    remote_sha, source = fetch_latest_app_source()
                    current = Path(__file__).read_bytes()
                    current_blob = (
                        b"blob "
                        + str(len(current)).encode("ascii")
                        + b"\0"
                        + current
                    )
                    current_sha = hashlib.sha1(current_blob).hexdigest()
                    result = (remote_sha, source, current_sha == remote_sha, None)
                except (
                    OSError,
                    urllib.error.URLError,
                    ValueError,
                    KeyError,
                    binascii.Error,
                    json.JSONDecodeError,
                    UnicodeDecodeError,
                    SyntaxError,
                ) as error:
                    result = (None, None, False, str(error))
                GLib.idle_add(self.finish_update_check, *result, not automatic)

            threading.Thread(target=worker, daemon=True).start()
            return False

        def finish_update_check(
            self, _sha, source, up_to_date, error, show_result: bool = True
        ) -> bool:
            if error:
                if not show_result:
                    self.status.set_text("Automatic update check failed")
                    return False
                message = (
                    "Unable to check for updates. The repository may be private "
                    "or unavailable to this device.\n\n"
                    f"Details: {error}"
                )
                self.show_update_message("Update check failed", message)
            elif up_to_date:
                if show_result:
                    self.show_update_message(
                        "PiBreeze is up to date", "You already have the latest version."
                    )
                else:
                    self.status.set_text("PiBreeze is up to date")
            else:
                dialog = Gtk.MessageDialog(
                    transient_for=self.window,
                    modal=True,
                    message_type=Gtk.MessageType.QUESTION,
                    buttons=Gtk.ButtonsType.YES_NO,
                    text="An update is available",
                )
                dialog.format_secondary_text(
                    "Install the latest PiBreeze version now? Restart PiBreeze "
                    "after updating to use it."
                )
                install = dialog.run() == Gtk.ResponseType.YES
                dialog.destroy()
                if install:
                    try:
                        install_app_source(Path(__file__).resolve(), source)
                        self.show_update_message(
                            "Update installed",
                            "PiBreeze was updated. Close and reopen it to use the new version.",
                        )
                    except (OSError, UnicodeDecodeError, SyntaxError, ValueError) as exc:
                        self.show_update_message(
                            "Update failed", f"Could not install the update:\n{exc}"
                        )
            self.status.set_text("Ready")
            return GLib.SOURCE_REMOVE

        def show_update_message(self, title: str, message: str) -> None:
            dialog = Gtk.MessageDialog(
                transient_for=self.window,
                modal=True,
                message_type=Gtk.MessageType.INFO,
                buttons=Gtk.ButtonsType.OK,
                text=title,
            )
            dialog.format_secondary_text(message)
            dialog.run()
            dialog.destroy()

        def current_view(self):
            page = self.notebook.get_nth_page(self.notebook.get_current_page())
            return getattr(page, "webview", None)

        def create_web_view(self, page):
            view = WebKit2.WebView.new_with_context(page.web_context)
            settings = view.get_settings()
            settings.set_enable_developer_extras(False)
            settings.set_property("enable-page-cache", False)
            settings.set_property("auto-load-images", self.load_images)
            view.connect("notify::title", self.on_title_changed)
            view.connect("notify::uri", self.on_uri_changed)
            view.connect("load-changed", self.on_load_changed)
            view.connect("load-failed", self.on_load_failed)
            view.connect("create", self.on_create_view)
            view.connect("web-process-terminated", self.on_process_terminated)
            view.connect("mouse-target-changed", self.on_mouse_target_changed)
            view.connect("resource-load-started", self.on_resource_load_started)
            manager = view.get_user_content_manager()
            manager.register_script_message_handler("pibreezeGame")
            manager.connect(
                "script-message-received::pibreezeGame",
                lambda _manager, message: self.on_game_message(view, message),
            )
            page.webview = view
            page.scroller.add(view)
            return view

        def new_tab(self, uri: str = HOME_URL, private: bool = False) -> None:
            context = (
                WebKit2.WebContext.new_ephemeral()
                if private
                else self.context
            )
            if private:
                context.set_cache_model(WebKit2.CacheModel.DOCUMENT_VIEWER)

            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            page.webview = None
            page.web_context = context
            page.private = private
            page.findbar = None
            page.background_since = None
            page.saved_uri = normalize_address(uri)
            page.saved_title = "Private tab" if private else "New tab"
            page.saved_zoom = 1.0
            page.saved_scroll = (0.0, 0.0)
            page.restore_scroll = False
            page.paused_label = None
            page.is_home = page.saved_uri == HOME_URL
            page.is_game = page.saved_uri == GAME_URL
            page.scroller = Gtk.ScrolledWindow()
            page.scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
            page.pack_start(page.scroller, True, True, 0)
            view = self.create_web_view(page)

            tab = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            logo_path = Path(__file__).resolve().parent / "assets" / "pibreeze-logo.svg"
            if logo_path.is_file():
                pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                    str(logo_path), 16, 16, True
                )
                logo = Gtk.Image.new_from_pixbuf(pixbuf)
            else:
                logo = Gtk.Image.new_from_icon_name("web-browser", Gtk.IconSize.MENU)
            title = Gtk.Label(label="Private tab" if private else "New tab")
            title.set_ellipsize(3)
            title.set_max_width_chars(24)
            close = Gtk.Button()
            close.set_relief(Gtk.ReliefStyle.NONE)
            close.set_image(self.icon_image("close.svg", "window-close-symbolic"))
            close.connect("clicked", lambda _button: self.close_page(page))
            tab.pack_start(logo, False, False, 0)
            tab.pack_start(title, True, True, 0)
            tab.pack_start(close, False, False, 0)
            page.tab_title = title
            page.tab_label = tab

            index = self.notebook.append_page(page, tab)
            self.notebook.set_tab_reorderable(page, True)
            self.notebook.set_current_page(index)
            self.update_tab_label_widths()
            page.show_all()
            self.load_page_uri(page, view, page.saved_uri)
            self.address.grab_focus()

        def load_page_uri(self, page, view, uri: str) -> None:
            page.saved_uri = uri
            page.is_home = uri == HOME_URL
            page.is_game = uri == GAME_URL
            if page.is_home:
                view.load_html(
                    homepage_html(
                        Path(__file__).resolve().parent
                        / "assets"
                        / "pibreeze-logo.svg",
                        [],
                    ),
                    HOME_URL,
                )
            elif page.is_game:
                high_scores = [] if page.private else self.store.recent_high_scores()
                view.load_html(game_html(high_scores), GAME_URL)
            else:
                view.load_uri(uri)

        def on_game_message(self, view, message) -> None:
            page = self.page_for(view)
            if not page or page.private or not page.is_game:
                return
            try:
                payload = json.loads(message.get_js_value().to_json(0))
                if (
                    not isinstance(payload, dict)
                    or payload.get("type") != "score"
                    or type(payload.get("score")) is not int
                    or payload["score"] < 0
                ):
                    raise ValueError("Invalid game score message.")
                self.store.add_high_score(payload["score"])
                self.status.set_text("Arcade high score saved")
            except (TypeError, ValueError, json.JSONDecodeError) as error:
                self.status.set_text(f"Could not save arcade score: {error}")

        def close_page(self, page) -> None:
            index = self.notebook.page_num(page)
            if index >= 0:
                if not page.private:
                    view = page.webview
                    uri = (view.get_uri() if view else None) or page.saved_uri
                    title = (view.get_title() if view else None) or page.saved_title
                    remember_closed_tab(self.closed_tabs, uri, title)
                    self.reopen_tab_item.set_sensitive(True)
                self.notebook.remove_page(index)
            if self.notebook.get_n_pages() == 0:
                self.new_tab()

        def reopen_closed_tab(self) -> None:
            if not self.closed_tabs:
                return
            uri, _title = self.closed_tabs.pop()
            self.reopen_tab_item.set_sensitive(bool(self.closed_tabs))
            self.new_tab(uri)

        def on_page_removed(self, _notebook, _child, _page_num) -> None:
            GLib.idle_add(self.refresh_navigation)

        def on_switch_page(self, _notebook, page, _page_num) -> None:
            now = time.monotonic()
            for index in range(self.notebook.get_n_pages()):
                tab_page = self.notebook.get_nth_page(index)
                if tab_page == page:
                    tab_page.background_since = None
                elif tab_page.background_since is None:
                    tab_page.background_since = now
            self.restore_page(page)
            if getattr(page, "is_home", False):
                self.address.set_text("")
            elif getattr(page, "is_game", False):
                self.address.set_text(GAME_URL)
            elif page.webview and page.webview.get_uri():
                self.address.set_text(page.webview.get_uri())
            self.refresh_navigation()

        def restore_page(self, page) -> None:
            if page.webview:
                return
            if page.paused_label:
                page.scroller.remove(page.paused_label)
                page.paused_label.destroy()
                page.paused_label = None
            view = self.create_web_view(page)
            view.set_zoom_level(page.saved_zoom)
            page.restore_scroll = True
            page.show_all()
            self.load_page_uri(page, view, page.saved_uri)
            page.tab_label.get_style_context().remove_class("paused-tab")

        def pause_page(self, page) -> bool:
            view = page.webview
            if not view:
                return False
            page.saved_uri = view.get_uri() or page.saved_uri
            page.saved_title = view.get_title() or page.saved_title
            page.saved_zoom = view.get_zoom_level()
            page.saved_scroll = (
                page.scroller.get_hadjustment().get_value(),
                page.scroller.get_vadjustment().get_value(),
            )
            page.is_home = page.saved_uri == HOME_URL
            page.is_game = page.saved_uri == GAME_URL
            if page.findbar:
                page.remove(page.findbar)
                page.findbar = None
            page.scroller.remove(view)
            page.webview = None
            view.destroy()
            label = Gtk.Label(
                label="Tab paused to save memory. Select this tab to restore it."
            )
            label.set_line_wrap(True)
            label.set_justify(Gtk.Justification.CENTER)
            page.scroller.add(label)
            page.paused_label = label
            label.show()
            page.tab_title.set_text(
                ("Private · " if page.private else "")
                + page.saved_title
            )
            page.tab_label.get_style_context().add_class("paused-tab")
            return True

        def on_tabs_size_allocate(self, _notebook, _allocation) -> None:
            self.update_tab_label_widths()

        def update_tab_label_widths(self) -> None:
            count = self.notebook.get_n_pages()
            if not count:
                return
            width_per_tab = self.notebook.get_allocated_width() / count
            for index in range(count):
                title = self.notebook.get_nth_page(index).tab_title
                title.set_visible(width_per_tab >= 100)
                if width_per_tab >= 100:
                    title.set_max_width_chars(
                        min(24, max(4, int((width_per_tab - 64) / 8)))
                    )

        def pause_idle_tabs(self) -> bool:
            now = time.monotonic()
            for index in range(self.notebook.get_n_pages()):
                page = self.notebook.get_nth_page(index)
                if (
                    index != self.notebook.get_current_page()
                    and background_tab_should_pause(
                        page.background_since,
                        now,
                        self.pause_background_tabs_enabled,
                    )
                ):
                    self.pause_page(page)
            return GLib.SOURCE_CONTINUE

        def pause_other_tabs(self) -> None:
            active_index = self.notebook.get_current_page()
            paused = 0
            for index in range(self.notebook.get_n_pages()):
                if index != active_index:
                    paused += self.pause_page(self.notebook.get_nth_page(index))
            self.status.set_text(f"Paused {paused} background tab(s)")

        def on_pause_tabs_toggled(self, item) -> None:
            self.pause_background_tabs_enabled = item.get_active()
            self.store.set_setting(
                "pause_background_tabs",
                "1" if self.pause_background_tabs_enabled else "0",
            )
            self.status.set_text(
                "Background tabs will pause after 3 minutes"
                if self.pause_background_tabs_enabled
                else "Automatic background-tab pausing disabled"
            )

        def on_load_images_toggled(self, item) -> None:
            self.load_images = item.get_active()
            self.store.set_setting("load_images", "1" if self.load_images else "0")
            for index in range(self.notebook.get_n_pages()):
                page = self.notebook.get_nth_page(index)
                if page.webview:
                    page.webview.get_settings().set_property(
                        "auto-load-images", self.load_images
                    )
            self.status.set_text(
                "Images enabled for new page loads"
                if self.load_images
                else "Images disabled for new page loads"
            )

        def navigate_from_entry(self, _entry) -> None:
            view = self.current_view()
            if view:
                uri = normalize_address(self.address.get_text())
                page = self.page_for(view)
                if page:
                    self.load_page_uri(page, view, uri)
                view.grab_focus()

        def on_title_changed(self, view, _param) -> None:
            page = self.page_for(view)
            if page:
                title = view.get_title() or "New tab"
                page.saved_title = title
                prefix = "Private · " if page.private else ""
                page.tab_title.set_text(prefix + title)
                page.tab_title.set_tooltip_text(title)
                if not page.private:
                    self.store.db.execute(
                        "UPDATE history SET title = ? WHERE id = "
                        "(SELECT id FROM history WHERE url = ? ORDER BY id DESC LIMIT 1)",
                        (title, view.get_uri()),
                    )
                    self.store.db.commit()
                self.refresh_navigation()

        def on_uri_changed(self, view, _param) -> None:
            page = self.page_for(view)
            if page:
                page.saved_uri = view.get_uri() or page.saved_uri
            if view == self.current_view():
                uri = view.get_uri() or ""
                if page and uri and uri != "about:blank":
                    page.is_home = uri == HOME_URL
                    page.is_game = uri == GAME_URL
                if page and page.is_home:
                    self.address.set_text("")
                elif page and page.is_game:
                    self.address.set_text(GAME_URL)
                else:
                    self.address.set_text(uri)
                self.bookmark_button.set_image(
                    self.icon_image(
                        "bookmark-saved.svg"
                        if self.store.is_bookmarked(uri)
                        else "bookmark.svg",
                        "starred-symbolic"
                        if self.store.is_bookmarked(uri)
                        else "non-starred-symbolic",
                    )
                )

        def on_load_changed(self, view, event) -> None:
            if event == WebKit2.LoadEvent.STARTED:
                self.status.set_text("Loading…")
            elif event == WebKit2.LoadEvent.FINISHED:
                page = self.page_for(view)
                if page and page.restore_scroll:
                    horizontal, vertical = page.saved_scroll
                    page.scroller.get_hadjustment().set_value(horizontal)
                    page.scroller.get_vadjustment().set_value(vertical)
                    page.restore_scroll = False
                if page and not page.private:
                    self.store.add_visit(view.get_uri() or "", view.get_title() or "")
                if page and page.is_game:
                    view.grab_focus()
                self.status.set_text("Private browsing" if page and page.private else "Ready")
            self.refresh_navigation()

        def on_load_failed(self, _view, _event, _uri, error) -> bool:
            self.status.set_text(f"Could not load page: {error.message}")
            return False

        def on_create_view(self, _view, _navigation_action):
            self.new_tab()
            return self.current_view()

        def on_process_terminated(self, view, reason) -> None:
            self.status.set_text(
                f"Page stopped unexpectedly ({reason.value_nick}). Reload to try again."
            )

        def on_mouse_target_changed(self, _view, hit_test, _modifiers) -> None:
            uri = hit_test.get_link_uri()
            self.status.set_text(uri if uri else "")

        def on_resource_load_started(self, _view, resource, _request) -> None:
            if should_block_request(resource.get_uri(), self.block_ads):
                resource.cancel()

        def on_ad_block_toggled(self, item) -> None:
            self.block_ads = item.get_active()
            self.store.set_setting("block_ads", "1" if self.block_ads else "0")
            self.status.set_text(
                "Ad and tracker blocking enabled"
                if self.block_ads
                else "Ad and tracker blocking disabled"
            )

        def page_for(self, view):
            for index in range(self.notebook.get_n_pages()):
                page = self.notebook.get_nth_page(index)
                if page.webview == view:
                    return page
            return None

        def refresh_navigation(self) -> None:
            view = self.current_view()
            if not view:
                self.back_button.set_sensitive(False)
                self.forward_button.set_sensitive(False)
                return
            self.back_button.set_sensitive(view.can_go_back())
            self.forward_button.set_sensitive(view.can_go_forward())

        def go_back(self) -> None:
            view = self.current_view()
            if view and view.can_go_back():
                view.go_back()

        def go_forward(self) -> None:
            view = self.current_view()
            if view and view.can_go_forward():
                view.go_forward()

        def reload_page(self) -> None:
            view = self.current_view()
            if view:
                page = self.page_for(view)
                if page and (page.is_home or page.is_game):
                    self.load_page_uri(page, view, page.saved_uri)
                else:
                    view.reload()

        def go_home(self) -> None:
            self.open_in_current(HOME_URL)

        def toggle_bookmark(self) -> None:
            view = self.current_view()
            if view and view.get_uri():
                saved = self.store.toggle_bookmark(
                    view.get_uri(), view.get_title() or view.get_uri()
                )
                self.status.set_text("Bookmark saved" if saved else "Bookmark removed")
                self.rebuild_bookmark_bar()
                self.on_uri_changed(view, None)

        def show_list(self, title: str, entries: list[tuple[str, str]]) -> None:
            dialog = Gtk.Dialog(
                title=title,
                transient_for=self.window,
                flags=Gtk.DialogFlags.DESTROY_WITH_PARENT,
            )
            dialog.add_button("Close", Gtk.ResponseType.CLOSE)
            dialog.set_default_size(560, 420)
            area = dialog.get_content_area()
            scroll = Gtk.ScrolledWindow()
            scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
            listing = Gtk.ListBox()
            listing.set_selection_mode(Gtk.SelectionMode.NONE)
            listing.connect(
                "row-activated",
                lambda _listing, row: self.open_in_current(row.target_uri),
            )
            scroll.add(listing)
            area.pack_start(scroll, True, True, 8)
            for label, uri in entries:
                row = Gtk.ListBoxRow()
                content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
                content.set_border_width(10)
                heading = Gtk.Label(label=label, xalign=0)
                heading.set_ellipsize(3)
                subheading = Gtk.Label(label=uri, xalign=0)
                subheading.set_ellipsize(3)
                content.pack_start(heading, False, False, 0)
                content.pack_start(subheading, False, False, 0)
                row.add(content)
                row.target_uri = uri
                listing.add(row)
            dialog.show_all()
            dialog.run()
            dialog.destroy()

        def show_bookmarks(self) -> None:
            self.show_list("Bookmarks", self.store.bookmarks())

        def show_history(self) -> None:
            self.show_list("History", self.store.recent_history())

        def open_in_current(self, uri: str) -> None:
            view = self.current_view()
            page = self.page_for(view) if view else None
            if view and page:
                self.load_page_uri(page, view, uri)

        def clear_history(self) -> None:
            self.store.clear_history()
            self.status.set_text("Browsing history cleared")

        def on_download_started(self, _context, download) -> None:
            download.connect("decide-destination", self.on_download_destination)
            download.connect("failed", self.on_download_failed)
            download.connect("finished", self.on_download_finished)
            self.status.set_text("Download started")

        def on_download_destination(self, download, suggested_filename) -> bool:
            downloads = Path.home() / "Downloads"
            downloads.mkdir(parents=True, exist_ok=True)
            destination = downloads / Path(suggested_filename).name
            stem, suffix = destination.stem, destination.suffix
            index = 1
            while destination.exists():
                destination = downloads / f"{stem} ({index}){suffix}"
                index += 1
            download.set_destination(destination.as_uri())
            self.downloads.append((str(destination), "In progress"))
            self.download_entries[id(download)] = len(self.downloads) - 1
            return True

        def on_download_failed(self, download, error) -> None:
            index = self.download_entries.get(id(download))
            if index is not None:
                self.downloads[index] = (self.downloads[index][0], "Failed")
            self.status.set_text(f"Download failed: {error.message}")

        def on_download_finished(self, download) -> None:
            index = self.download_entries.get(id(download))
            destination = download.get_destination()
            if index is not None:
                self.downloads[index] = (self.downloads[index][0], "Complete")
            self.status.set_text(f"Downloaded to {destination}")

        def show_downloads(self) -> None:
            self.show_list("Downloads", list(reversed(self.downloads)))

        def show_find(self) -> None:
            page = self.notebook.get_nth_page(self.notebook.get_current_page())
            if not page:
                return
            if page.findbar:
                page.findbar.show()
                page.findbar.entry.grab_focus()
                return
            bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            bar.set_border_width(6)
            entry = Gtk.Entry()
            entry.set_placeholder_text("Find in page")
            entry.connect("changed", self.find_text_changed, page.webview)
            entry.connect("activate", lambda _entry: page.webview.get_find_controller().search_next())
            bar.pack_start(entry, True, True, 0)
            for text, callback in (
                ("↑", lambda: page.webview.get_find_controller().search_previous()),
                ("↓", lambda: page.webview.get_find_controller().search_next()),
                ("×", lambda: self.close_find(page)),
            ):
                button = Gtk.Button(label=text)
                button.connect("clicked", lambda _b, cb=callback: cb())
                bar.pack_start(button, False, False, 0)
            page.pack_start(bar, False, False, 0)
            page.findbar = bar
            bar.entry = entry
            page.reorder_child(bar, 0)
            bar.show_all()
            entry.grab_focus()

        def find_text_changed(self, entry, view) -> None:
            text = entry.get_text()
            finder = view.get_find_controller()
            if text:
                finder.search(text, WebKit2.FindOptions.CASE_INSENSITIVE, 100)
            else:
                finder.search_finish()

        def close_find(self, page) -> None:
            page.webview.get_find_controller().search_finish()
            page.remove(page.findbar)
            page.findbar = None

        def set_zoom(self, value: float) -> None:
            view = self.current_view()
            if view:
                view.set_zoom_level(max(0.5, min(2.0, value)))

        def change_zoom(self, amount: float) -> None:
            view = self.current_view()
            if view:
                self.set_zoom(view.get_zoom_level() + amount)

        def show_about(self) -> None:
            dialog = Gtk.AboutDialog(transient_for=self.window, modal=True)
            dialog.set_program_name(APP_NAME)
            dialog.set_version("0.1.0")
            dialog.set_comments("A calm, lightweight browser built for Raspberry Pi.")
            dialog.set_website("https://github.com/RozodOfficial/pibreeze")
            dialog.run()
            dialog.destroy()

        def on_key_press(self, _widget, event):
            control = event.state & Gtk.accelerator_get_default_mod_mask()
            key = event.keyval
            tab_switch_modifiers = (
                Gdk.ModifierType.CONTROL_MASK,
                Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK,
            )
            if key == Gdk.KEY_Tab and control in tab_switch_modifiers:
                self.switch_tab(
                    -1 if control & Gdk.ModifierType.SHIFT_MASK else 1
                )
                return True
            if control & Gdk.ModifierType.CONTROL_MASK:
                if key in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
                    self.change_zoom(0.1)
                    return True
                if key in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
                    self.change_zoom(-0.1)
                    return True
                if key in (Gdk.KEY_0, Gdk.KEY_KP_0):
                    self.set_zoom(1.0)
                    return True
            if control == Gdk.ModifierType.CONTROL_MASK:
                actions = {
                    Gdk.KEY_l: self.focus_address,
                    Gdk.KEY_t: self.new_tab,
                    Gdk.KEY_w: self.close_current_tab,
                    Gdk.KEY_r: self.reload_page,
                    Gdk.KEY_d: self.toggle_bookmark,
                    Gdk.KEY_h: self.show_history,
                    Gdk.KEY_j: self.show_downloads,
                    Gdk.KEY_f: self.show_find,
                }
                action = actions.get(key)
                if action:
                    action()
                    return True
            if control == (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK):
                if Gdk.keyval_to_lower(key) == Gdk.KEY_t:
                    self.reopen_closed_tab()
                    return True
                if Gdk.keyval_to_lower(key) == Gdk.KEY_p:
                    self.new_tab(HOME_URL, private=True)
                    return True
            return False

        def focus_address(self) -> None:
            self.address.grab_focus()
            self.address.select_region(0, -1)

        def close_current_tab(self) -> None:
            page = self.notebook.get_nth_page(self.notebook.get_current_page())
            if page:
                self.close_page(page)

        def switch_tab(self, direction: int) -> None:
            count = self.notebook.get_n_pages()
            current = self.notebook.get_current_page()
            target = next_tab_index(current, count, direction)
            if target >= 0:
                self.notebook.set_current_page(target)

    from gi.repository import Gdk

    return PiBreeze().run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
