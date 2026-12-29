import base64
import hashlib
import os
import stat
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pibreeze import (
    BACKGROUND_TAB_PAUSE_SECONDS,
    BrowserStore,
    GAME_URL,
    HOME_URL,
    MAX_HIGH_SCORES,
    MAX_RECENT_CLOSED_TABS,
    MAX_HISTORY,
    background_tab_should_pause,
    browser_storage_paths,
    create_website_data_manager,
    decode_update_response,
    game_html,
    homepage_html,
    install_app_source,
    next_tab_index,
    normalize_address,
    remember_closed_tab,
    should_block_request,
)


class AddressTests(unittest.TestCase):
    def test_searches_plain_words_and_empty_input(self):
        self.assertEqual(normalize_address(""), HOME_URL)
        self.assertEqual(normalize_address("pibreeze://home"), HOME_URL)
        self.assertEqual(normalize_address("pibreeze://game"), GAME_URL)
        self.assertEqual(
            normalize_address("raspberry pi browser"),
            "https://duckduckgo.com/?q=raspberry+pi+browser",
        )

    def test_adds_https_and_keeps_explicit_schemes(self):
        self.assertEqual(normalize_address("example.com"), "https://example.com")
        self.assertEqual(normalize_address("http://example.com"), "http://example.com")
        self.assertEqual(normalize_address("file:///tmp/page.html"), "file:///tmp/page.html")

    def test_rejects_unsupported_schemes_into_search(self):
        self.assertEqual(
            normalize_address("javascript:alert(1)"),
            "https://duckduckgo.com/?q=javascript%3Aalert%281%29",
        )


class BrowserStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = BrowserStore(Path(self.temp.name) / "browser.db")

    def tearDown(self):
        self.store.db.close()
        self.temp.cleanup()

    def test_bookmarks_can_be_toggled(self):
        self.assertTrue(self.store.toggle_bookmark("https://example.com", "Example"))
        self.assertEqual(self.store.bookmarks(), [("https://example.com", "Example")])
        self.assertFalse(self.store.toggle_bookmark("https://example.com", "Example"))
        self.assertEqual(self.store.bookmarks(), [])

    def test_bookmarks_support_nested_folders_custom_names_and_icon_only(self):
        work = self.store.add_bookmark_folder("Work")
        projects = self.store.add_bookmark_folder("Projects", work)
        bookmark = self.store.add_bookmark(
            "https://example.com", "My project", projects, True, b"icon"
        )

        self.assertEqual(
            self.store.bookmark_folders(),
            [(None, "Bookmarks"), (work, "Work"), (projects, "Work / Projects")],
        )
        item = self.store.bookmark_items(projects)[0]
        self.assertEqual(
            (item[0], item[2], item[3], item[4], item[5], item[6]),
            (bookmark, "bookmark", "My project", "https://example.com", 1, b"icon"),
        )

        self.store.update_bookmark(
            bookmark, "Renamed project", "https://example.org", work, False
        )
        self.assertEqual(
            self.store.bookmark_items(work)[1][3:6],
            ("Renamed project", "https://example.org", 0),
        )

        self.store.delete_bookmark_item(work)
        self.assertEqual(self.store.bookmarks(), [])

    def test_legacy_bookmark_migration_does_not_restore_deleted_bookmarks(self):
        path = Path(self.temp.name) / "legacy.db"
        connection = sqlite3.connect(path)
        connection.execute(
            "CREATE TABLE bookmarks (url TEXT PRIMARY KEY, title TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO bookmarks (url, title) VALUES (?, ?)",
            ("https://example.com", "Example"),
        )
        connection.commit()
        connection.close()

        migrated = BrowserStore(path)
        self.assertEqual(migrated.bookmarks(), [("https://example.com", "Example")])
        self.assertFalse(
            migrated.toggle_bookmark("https://example.com", "Example")
        )
        migrated.db.close()

        reopened = BrowserStore(path)
        try:
            self.assertEqual(reopened.bookmarks(), [])
            self.assertEqual(
                reopened.db.execute("SELECT COUNT(*) FROM bookmarks").fetchone()[0],
                1,
            )
        finally:
            reopened.db.close()

    def test_history_skips_local_pages_and_stays_bounded(self):
        self.store.add_visit("file:///tmp/private.html", "Local")
        for index in range(MAX_HISTORY + 1):
            self.store.add_visit(f"https://example.com/{index}", str(index))
        visits = self.store.recent_history(MAX_HISTORY + 5)
        self.assertEqual(len(visits), MAX_HISTORY)
        self.assertEqual(visits[0], (f"https://example.com/{MAX_HISTORY}", str(MAX_HISTORY)))

    def test_browser_data_files_are_private_to_the_current_user(self):
        self.assertEqual(stat.S_IMODE(self.store.path.parent.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.store.path.stat().st_mode), 0o600)

    def test_settings_are_persisted(self):
        self.assertEqual(self.store.get_setting("block_ads", "1"), "1")
        self.store.set_setting("block_ads", "0")
        self.assertEqual(self.store.get_setting("block_ads", "1"), "0")

    def test_arcade_scores_keep_only_the_top_ten(self):
        for score in range(MAX_HIGH_SCORES + 3):
            self.store.add_high_score(score)

        self.assertEqual(self.store.recent_high_scores(), list(range(12, 2, -1)))
        with self.assertRaisesRegex(ValueError, "non-negative integers"):
            self.store.add_high_score(-1)


class BrowserStorageTests(unittest.TestCase):
    def test_persistent_web_data_uses_xdg_directories(self):
        with patch.dict(
            "os.environ",
            {
                "XDG_DATA_HOME": "/tmp/pibreeze-data",
                "XDG_CACHE_HOME": "/tmp/pibreeze-cache",
            },
        ):
            self.assertEqual(
                browser_storage_paths(),
                (
                    Path("/tmp/pibreeze-data/pibreeze/web-data"),
                    Path("/tmp/pibreeze-cache/pibreeze/web-cache"),
                ),
            )

    def test_website_data_manager_uses_supported_gobject_constructor(self):
        class WebsiteDataManager:
            def __init__(self, **properties):
                self.properties = properties

        class WebKit:
            pass

        WebKit.WebsiteDataManager = WebsiteDataManager
        manager = create_website_data_manager(
            WebKit, Path("/data/pibreeze"), Path("/cache/pibreeze")
        )

        self.assertEqual(
            manager.properties,
            {
                "base_data_directory": "/data/pibreeze",
                "base_cache_directory": "/cache/pibreeze",
            },
        )


class HomepageTests(unittest.TestCase):
    def test_homepage_falls_back_to_text_without_logo(self):
        with tempfile.TemporaryDirectory() as temporary:
            page = homepage_html(Path(temporary) / "missing.svg", [])

        self.assertIn('class="logo-fallback"', page)
        self.assertIn("Search the web", page)

    def test_homepage_embeds_logo_and_escapes_bookmark_content(self):
        with tempfile.TemporaryDirectory() as temporary:
            logo = Path(temporary) / "logo.svg"
            logo.write_text("<svg></svg>")
            page = homepage_html(
                logo, [("https://example.com/?a=1&b=2", "<Example>")]
            )

        self.assertIn("data:image/svg+xml;base64,", page)
        self.assertIn("&lt;Example&gt;", page)
        self.assertIn("a=1&amp;b=2", page)


class ArcadeGameTests(unittest.TestCase):
    def test_game_is_self_contained_pixel_art_and_displays_saved_scores(self):
        page = game_html([900, 500])

        self.assertIn("image-rendering: pixelated", page)
        self.assertIn("PRESS SPACE TO START", page)
        self.assertIn("scores = [900, 500]", page)
        self.assertNotIn("https://", page)


class AdBlockTests(unittest.TestCase):
    def test_blocks_known_hosts_and_subdomains_only(self):
        self.assertTrue(should_block_request("https://google-analytics.com/pixel"))
        self.assertTrue(should_block_request("https://stats.hotjar.com/"))
        self.assertFalse(should_block_request("https://notgoogle-analytics.com/"))
        self.assertFalse(should_block_request("https://example.com/"))
        self.assertFalse(
            should_block_request("https://google-analytics.com/", enabled=False)
        )


class BackgroundTabTests(unittest.TestCase):
    def test_pauses_only_after_delay_and_when_enabled(self):
        now = 1000
        self.assertFalse(background_tab_should_pause(None, now))
        self.assertFalse(
            background_tab_should_pause(now, now + BACKGROUND_TAB_PAUSE_SECONDS - 1)
        )
        self.assertTrue(
            background_tab_should_pause(now, now + BACKGROUND_TAB_PAUSE_SECONDS)
        )
        self.assertFalse(
            background_tab_should_pause(
                now, now + BACKGROUND_TAB_PAUSE_SECONDS, enabled=False
            )
        )


class ClosedTabTests(unittest.TestCase):
    def test_closed_tabs_are_kept_in_restore_order_with_a_small_cap(self):
        history = []
        for index in range(MAX_RECENT_CLOSED_TABS + 2):
            remember_closed_tab(history, f"https://example.com/{index}", str(index))

        self.assertEqual(len(history), MAX_RECENT_CLOSED_TABS)
        self.assertEqual(history[-1], ("https://example.com/11", "11"))
        self.assertEqual(history[0], ("https://example.com/2", "2"))

    def test_keyboard_tab_cycling_wraps_in_both_directions(self):
        self.assertEqual(next_tab_index(2, 3), 0)
        self.assertEqual(next_tab_index(0, 3, -1), 2)
        self.assertEqual(next_tab_index(0, 0), -1)


class UpdateTests(unittest.TestCase):
    def test_validates_github_blob_before_accepting_update(self):
        source = b"APP_VERSION = '0.2.0'\n"
        blob = b"blob " + str(len(source)).encode("ascii") + b"\0" + source
        encoded = base64.b64encode(source).decode("ascii")
        response = {
            "type": "file",
            "encoding": "base64",
            "content": encoded[:8] + "\n" + encoded[8:] + "\n",
            "sha": hashlib.sha1(blob).hexdigest(),
        }

        sha, decoded = decode_update_response(response)

        self.assertEqual(decoded, source)
        self.assertEqual(sha, response["sha"])

    def test_rejects_update_with_invalid_git_blob_hash(self):
        with self.assertRaisesRegex(ValueError, "integrity check"):
            decode_update_response(
                {
                    "type": "file",
                    "encoding": "base64",
                    "content": base64.b64encode(b"safe = True\n").decode("ascii"),
                    "sha": "0" * 40,
                }
            )

    def test_update_replaces_source_atomically_and_keeps_file_mode(self):
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "pibreeze.py"
            destination.write_text("old = True\n")
            destination.chmod(0o755)

            install_app_source(destination, b"new = True\n")

            self.assertEqual(destination.read_bytes(), b"new = True\n")
            self.assertEqual(stat.S_IMODE(destination.stat().st_mode), 0o755)
            self.assertEqual(list(Path(temporary).iterdir()), [destination])


class InstallerTests(unittest.TestCase):
    def test_installer_copies_browser_and_creates_menu_launcher(self):
        project_dir = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temporary:
            temp_dir = Path(temporary)
            stub_dir = temp_dir / "bin"
            stub_dir.mkdir()
            for command, contents in {
                "apt-get": "#!/bin/sh\nexit 0\n",
                "apt-cache": "#!/bin/sh\nexit 0\n",
                "sudo": '#!/bin/sh\nexec "$@"\n',
                "update-desktop-database": "#!/bin/sh\nexit 0\n",
            }.items():
                stub = stub_dir / command
                stub.write_text(contents)
                stub.chmod(0o755)

            data_home = temp_dir / "data"
            env = os.environ.copy()
            env["HOME"] = str(temp_dir / "home")
            env["XDG_DATA_HOME"] = str(data_home)
            env["PATH"] = os.pathsep.join((str(stub_dir), env["PATH"]))
            result = subprocess.run(
                ["bash", str(project_dir / "install.sh")],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )

            app_dir = data_home / "pibreeze"
            launcher = data_home / "applications" / "pibreeze.desktop"
            self.assertTrue((app_dir / "pibreeze.py").is_file())
            self.assertTrue((app_dir / "assets" / "pibreeze-logo.svg").is_file())
            self.assertTrue((app_dir / "assets" / "icons" / "back.svg").is_file())
            subprocess.run(
                ["bash", str(project_dir / "install.sh")],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertFalse((app_dir / "assets" / "assets").exists())
            self.assertIn(f'Exec=python3 "{app_dir}/pibreeze.py"', launcher.read_text())
            self.assertIn("PiBreeze installed", result.stdout)


if __name__ == "__main__":
    unittest.main()
