from html.parser import HTMLParser
from pathlib import Path
import tempfile
import unittest

from build_public import build_public


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hrefs = []

    def handle_starttag(self, tag, attrs):
        href = dict(attrs).get("href")
        if href and not href.startswith("#"):
            self.hrefs.append(href)


class HostedPagesTest(unittest.TestCase):
    def test_both_pages_link_home_and_resolve_their_assets_inside_the_module(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            build_public(output)
            for name in ("index.html", "releases.html"):
                with self.subTest(name=name):
                    links = Links()
                    links.feed((output / name).read_text(encoding="utf-8"))
                    self.assertIn("/", links.hrefs)
                    self.assertIn("./", links.hrefs)
                    self.assertIn("releases.html", links.hrefs)
                    for href in links.hrefs:
                        if href in ("/", "./"):
                            continue
                        self.assertFalse(href.startswith("/"), href)
                        self.assertTrue((output / href).is_file(), href)
