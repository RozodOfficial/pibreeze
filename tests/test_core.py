import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pibreeze import (
    BrowserStore,
    MAX_HISTORY,
    browser_storage_paths,
    create_website_data_manager,
    normalize_address,
)


class AddressTests(unittest.TestCase):
    def test_searches_plain_words_and_empty_input(self):
        self.assertEqual(normalize_address(""), "https://duckduckgo.com")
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
            self.assertIn(f'Exec=python3 "{app_dir}/pibreeze.py"', launcher.read_text())
            self.assertIn("PiBreeze installed", result.stdout)


if __name__ == "__main__":
    unittest.main()
