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
        ips = {"hd": "10.0.0.1", "uhd": "10.0.0.2", "sonarr": "10.0.0.3"}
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

    def test_inline_urls(self):
        content = "instances: [{name: hd, url: http://a:7878}, {name: uhd, url: http://b:7878}]"
        self.path.write_text(content)
        self.resolve("hd:7878", "uhd:7878")
        self.assertEqual(self.path.read_text(), content.replace("//a", "//10.0.0.1").replace("//b", "//10.0.0.2"))

    def test_other_config_layout(self):
        self.path.write_text("sonarr: http://old:8989\n")
        self.resolve("sonarr:8989")
        self.assertEqual(self.path.read_text(), "sonarr: http://10.0.0.3:8989\n")
