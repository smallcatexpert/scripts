import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import resolve_and_patch as resolver


class ResolverTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "config.yml"
        self.original = """instances:
  - name: hd
    url: 'http://old:7878/base' # keep
  - url: https://old:7878
    name: uhd
  - name: TV
    url: http://old:8989
# http://old:7878
"""
        self.path.write_text(self.original)

    def resolve(self, *pairs):
        ips = {"hd": "10.0.0.1", "uhd": "10.0.0.2", "sonarr": "10.0.0.3",
               "radarr-anime": "10.0.0.4", "4k": "10.0.0.5", "sonarr-anime": "10.0.0.6", "tv": "10.0.0.7"}
        with patch.object(resolver, "resolve_ip", side_effect=ips.get), \
                patch("sys.argv", ["resolver", str(self.path), *pairs]):
            resolver.main()

    def test_shared_and_unique_ports(self):
        args = ("uhd:7878", "sonarr:8989", "hd:7878")
        self.resolve(*args)
        expected = self.original.replace("old", "10.0.0.1", 1).replace(
            "old", "10.0.0.2", 1).replace("old", "10.0.0.3", 1)
        self.assertEqual(self.path.read_text(), expected)
        with patch("builtins.print") as log:
            self.resolve(*args)
            log.assert_called_with(f"Addresses already current in {self.path}")
        self.assertEqual(self.path.read_text(), expected)

    def test_ambiguous_names_leave_file_untouched(self):
        for name in ("hd", "missing"):
            content = self.original.replace("name: uhd", "name: " + name)
            self.path.write_text(content)
            with self.assertRaises(SystemExit):
                self.resolve("hd:7878", "uhd:7878", "sonarr:8989")
            self.assertEqual(self.path.read_text(), content)

    def test_missing_container_leaves_file_untouched(self):
        with self.assertRaises(SystemExit):
            self.resolve("hd:7878", "sonarr:8989")
        self.assertEqual(self.path.read_text(), self.original)

    def test_inline_urls_with_custom_radarr_and_sonarr_names(self):
        content = """instances:
  - {name: radarr-anime, url: http://a:7878}
  - {name: tv, url: http://b:8989}
  - {name: 4k, url: http://c:7878}
  - {name: sonarr-anime, url: http://d:8989}
"""
        self.path.write_text(content)
        self.resolve("sonarr-anime:8989", "4k:7878", "tv:8989", "radarr-anime:7878")
        expected = content.replace("//a", "//10.0.0.4").replace("//b", "//10.0.0.7")
        expected = expected.replace("//c", "//10.0.0.5").replace("//d", "//10.0.0.6")
        self.assertEqual(self.path.read_text(), expected)

    def test_discover_names_and_ports_from_yaml(self):
        content = """instances:
  - {name: radarr-whatever, url: http://old:7878}
  - {name: movies, url: http://old:7878}
  - {name: sonarr-family, url: http://old:9999/base}
  - {name: Sonarr, url: http://old:8989}
"""
        self.path.write_text(content)
        names = ["radarr-whatever", "movies", "sonarr-family", "sonarr"]
        ips = {name: f"10.0.0.{i}" for i, name in enumerate(names, 1)}
        with patch.object(resolver, "resolve_ip", side_effect=ips.get), \
                patch("sys.argv", ["resolver", str(self.path), "--from-instances"]):
            resolver.main()
        for ip in ips.values():
            content = content.replace("old", ip, 1)
        self.assertEqual(self.path.read_text(), content)

    def test_discovery_failure_does_not_write(self):
        self.path.write_text(self.original.replace("name: TV", "name: unavailable"))
        before = self.path.read_bytes()
        with self.assertRaises(SystemExit):
            self.resolve("--from-instances")
        self.assertEqual(self.path.read_bytes(), before)

    def test_other_config_layout(self):
        self.path.write_text("sonarr: http://old:8989\n")
        self.resolve("sonarr:8989")
        self.assertEqual(self.path.read_text(), "sonarr: http://10.0.0.3:8989\n")
