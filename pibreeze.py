#!/usr/bin/env python3
"""PiBreeze: a lightweight GTK/WebKit browser for Raspberry Pi."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote_plus, urlparse

APP_NAME = "PiBreeze"
HOME_URL = "https://duckduckgo.com"
SEARCH_URL = "https://duckduckgo.com/?q={}"
MAX_HISTORY = 500
UPDATE_CONTENTS_URL = (
    "https://api.github.com/repos/RozodOfficial/pibreeze/contents/pibreeze.py?ref=main"
)


def normalize_address(value: str) -> str:
    """Turn an address-bar value into a URL or a search request."""
    value = value.strip()
    if not value:
        return HOME_URL
    if any(char.isspace() for char in value) or "." not in value:
        return SEARCH_URL.format(quote_plus(value))
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", value):
        value = "https://" + value
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https", "file"}:
        return SEARCH_URL.format(quote_plus(value))
    return value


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
    source = base64.b64decode(response["content"], validate=True)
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
        os.chmod(self.path, 0o600)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS bookmarks "
            "(url TEXT PRIMARY KEY, title TEXT NOT NULL)"
        )
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS history "
            "(id INTEGER PRIMARY KEY, url TEXT NOT NULL, title TEXT NOT NULL, "
            "visited_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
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
            "SELECT url, title FROM bookmarks ORDER BY title COLLATE NOCASE"
        ).fetchall()

    def is_bookmarked(self, url: str) -> bool:
        return self.db.execute(
            "SELECT 1 FROM bookmarks WHERE url = ?", (url,)
        ).fetchone() is not None

    def toggle_bookmark(self, url: str, title: str) -> bool:
        if self.is_bookmarked(url):
            self.db.execute("DELETE FROM bookmarks WHERE url = ?", (url,))
            saved = False
        else:
            self.db.execute(
                "INSERT OR REPLACE INTO bookmarks (url, title) VALUES (?, ?)",
                (url, title or url),
            )
            saved = True
        self.db.commit()
        return saved

    def recent_history(self, limit: int = 100) -> list[tuple[str, str]]:
        return self.db.execute(
            "SELECT url, title FROM history ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()

    def clear_history(self) -> None:
        self.db.execute("DELETE FROM history")
        self.db.commit()


def main() -> int:
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        try:
            gi.require_version("WebKit2", "4.1")
        except ValueError:
            gi.require_version("WebKit2", "4.0")
        from gi.repository import Gio, GLib, Gtk, WebKit2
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

        def do_activate(self) -> None:
            if self.window is None:
                self.build_window()
            self.window.show_all()
            self.window.present()

        def do_open(self, files, _hint) -> None:
            self.do_activate()
            for file in files:
                self.new_tab(file.get_uri())

        def build_window(self) -> None:
            self.window = Gtk.ApplicationWindow(application=self)
            self.window.set_title(APP_NAME)
            self.window.set_default_size(1120, 760)
            self.window.set_icon_name("web-browser")
            self.window.connect("key-press-event", self.on_key_press)

            outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
            self.window.add(outer)

            self.toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            self.toolbar.set_name("toolbar")
            self.toolbar.set_border_width(10)
            outer.pack_start(self.toolbar, False, False, 0)

            self.back_button = self.tool_button("go-previous-symbolic", "Back", self.go_back)
            self.forward_button = self.tool_button(
                "go-next-symbolic", "Forward", self.go_forward
            )
            self.reload_button = self.tool_button(
                "view-refresh-symbolic", "Reload", self.reload_page
            )
            self.home_button = self.tool_button(
                "go-home-symbolic", "Home", self.go_home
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
                "starred-symbolic", "Bookmark this page", self.toggle_bookmark
            )
            self.toolbar.pack_start(self.bookmark_button, False, False, 0)
            self.toolbar.pack_start(
                self.tool_button("list-add-symbolic", "New tab", self.new_tab),
                False,
                False,
                0,
            )

            self.menu_button = Gtk.MenuButton()
            self.menu_button.set_image(
                Gtk.Image.new_from_icon_name("open-menu-symbolic", Gtk.IconSize.BUTTON)
            )
            self.menu_button.set_tooltip_text("Browser menu")
            self.menu_button.set_popover(self.make_menu())
            self.toolbar.pack_start(self.menu_button, False, False, 0)

            self.notebook = Gtk.Notebook()
            self.notebook.set_scrollable(True)
            self.notebook.set_show_border(False)
            self.notebook.connect("switch-page", self.on_switch_page)
            self.notebook.connect("page-removed", self.on_page_removed)
            outer.pack_start(self.notebook, True, True, 0)

            self.status = Gtk.Label()
            self.status.set_name("status")
            self.status.set_xalign(0)
            self.status.set_border_width(4)
            outer.pack_start(self.status, False, False, 0)
            self.install_style()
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
                notebook header { background: #f5f7fb; }
                notebook tab { padding: 7px 12px; }
            """
            provider = Gtk.CssProvider()
            provider.load_from_data(css)
            Gtk.StyleContext.add_provider_for_screen(
                self.window.get_screen(),
                provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )

        def tool_button(self, icon: str, tooltip: str, callback) -> Gtk.Button:
            button = Gtk.Button()
            button.set_relief(Gtk.ReliefStyle.NONE)
            button.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
            button.set_tooltip_text(tooltip)
            button.connect("clicked", lambda _button: callback())
            return button

        def menu_item(self, box: Gtk.Box, label: str, callback) -> None:
            button = Gtk.ModelButton()
            button.set_text(label)
            button.connect("clicked", lambda *_args: callback())
            box.pack_start(button, False, False, 0)

        def make_menu(self) -> Gtk.Popover:
            popover = Gtk.Popover()
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            box.set_border_width(8)
            popover.add(box)
            for label, action in (
                ("Bookmarks", self.show_bookmarks),
                ("History", self.show_history),
                ("Downloads", self.show_downloads),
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
            return popover

        def check_for_updates(self) -> None:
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
                GLib.idle_add(self.finish_update_check, *result)

            threading.Thread(target=worker, daemon=True).start()

        def finish_update_check(self, _sha, source, up_to_date, error) -> bool:
            if error:
                message = (
                    "Unable to check for updates. The repository may be private "
                    "or unavailable to this device.\n\n"
                    f"Details: {error}"
                )
                self.show_update_message("Update check failed", message)
            elif up_to_date:
                self.show_update_message(
                    "PiBreeze is up to date", "You already have the latest version."
                )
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

        def new_tab(self, uri: str = HOME_URL, private: bool = False) -> None:
            context = (
                WebKit2.WebContext.new_ephemeral()
                if private
                else self.context
            )
            if private:
                context.set_cache_model(WebKit2.CacheModel.DOCUMENT_VIEWER)
            view = WebKit2.WebView.new_with_context(context)
            settings = view.get_settings()
            settings.set_enable_developer_extras(False)
            # Avoid retaining back/forward page snapshots in memory.
            settings.set_property("enable-page-cache", False)
            view.connect("notify::title", self.on_title_changed)
            view.connect("notify::uri", self.on_uri_changed)
            view.connect("load-changed", self.on_load_changed)
            view.connect("load-failed", self.on_load_failed)
            view.connect("create", self.on_create_view)
            view.connect("web-process-terminated", self.on_process_terminated)
            view.connect("mouse-target-changed", self.on_mouse_target_changed)

            page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            page.webview = view
            page.private = private
            page.findbar = None
            page.scroller = Gtk.ScrolledWindow()
            page.scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
            page.scroller.add(view)
            page.pack_start(page.scroller, True, True, 0)

            tab = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            title = Gtk.Label(label="Private tab" if private else "New tab")
            title.set_ellipsize(3)
            title.set_max_width_chars(20)
            close = Gtk.Button()
            close.set_relief(Gtk.ReliefStyle.NONE)
            close.set_image(
                Gtk.Image.new_from_icon_name("window-close-symbolic", Gtk.IconSize.MENU)
            )
            close.connect("clicked", lambda _button: self.close_page(page))
            tab.pack_start(title, True, True, 0)
            tab.pack_start(close, False, False, 0)
            page.tab_title = title

            index = self.notebook.append_page(page, tab)
            self.notebook.set_tab_reorderable(page, True)
            self.notebook.set_current_page(index)
            page.show_all()
            view.load_uri(normalize_address(uri))
            self.address.grab_focus()

        def close_page(self, page) -> None:
            index = self.notebook.page_num(page)
            if index >= 0:
                self.notebook.remove_page(index)
            if self.notebook.get_n_pages() == 0:
                self.new_tab()

        def on_page_removed(self, _notebook, _child, _page_num) -> None:
            GLib.idle_add(self.refresh_navigation)

        def on_switch_page(self, _notebook, page, _page_num) -> None:
            if page.webview.get_uri():
                self.address.set_text(page.webview.get_uri())
            self.refresh_navigation()

        def navigate_from_entry(self, _entry) -> None:
            view = self.current_view()
            if view:
                view.load_uri(normalize_address(self.address.get_text()))
                view.grab_focus()

        def on_title_changed(self, view, _param) -> None:
            page = self.page_for(view)
            if page:
                title = view.get_title() or "New tab"
                prefix = "Private · " if page.private else ""
                page.tab_title.set_text(prefix + title[:24])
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
            if view == self.current_view():
                uri = view.get_uri() or ""
                self.address.set_text(uri)
                self.bookmark_button.set_image(
                    Gtk.Image.new_from_icon_name(
                        "starred-symbolic"
                        if self.store.is_bookmarked(uri)
                        else "non-starred-symbolic",
                        Gtk.IconSize.BUTTON,
                    )
                )

        def on_load_changed(self, view, event) -> None:
            if event == WebKit2.LoadEvent.STARTED:
                self.status.set_text("Loading…")
            elif event == WebKit2.LoadEvent.FINISHED:
                page = self.page_for(view)
                if page and not page.private:
                    self.store.add_visit(view.get_uri() or "", view.get_title() or "")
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

        def page_for(self, view):
            for index in range(self.notebook.get_n_pages()):
                page = self.notebook.get_nth_page(index)
                if page.webview == view:
                    return page
            return None

        def refresh_navigation(self) -> None:
            view = self.current_view()
            if not view:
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
            if view:
                view.load_uri(uri)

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

    from gi.repository import Gdk

    return PiBreeze().run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
