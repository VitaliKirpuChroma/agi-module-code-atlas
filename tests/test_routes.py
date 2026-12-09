"""Tests for the page: its JSON routes, indexing from the page, PNG export into the output folder, and the shell."""

import tempfile
import time
import unittest
from pathlib import Path

import main
from kit import RecordingAgi
from kit.testing import Client, config
from tests.fixture import make_repo

HERE = Path(__file__).resolve().parent.parent
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32


class Routes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.root = make_repo(base / "shop")
        self.app = main.build(config(base, HERE, churn_days="0"), agi=RecordingAgi())
        self.c = Client(self.app)
        self.c.text("index_repo", {"path": str(self.root)})

    def tearDown(self):
        self.app.service.db.close()
        self.tmp.cleanup()

    def test_page_shell(self):
        page = self.c.get("").decode("utf-8")
        self.assertIn("app.js", page)
        self.assertNotIn("http://", page.replace("http://www.w3.org", ""))

    def test_repos_graph_file(self):
        repos = self.c.get("api/repos")["repos"]
        self.assertEqual([r["name"] for r in repos], ["shop"])
        graph = self.c.get("api/graph")
        self.assertEqual(len(graph["nodes"]), 25)
        self.assertTrue(all(0 <= e[0] < 25 and 0 <= e[1] < 25 for e in graph["edges"]))
        card = self.c.get("api/file", path="pyapp/core.py")
        self.assertEqual([s["name"] for s in card["symbols"]][:2], ["Engine", "__init__"])
        self.assertIn("pyapp/cli.py", [r["path"] for r in card["importers"]])

    def test_tabs_data(self):
        self.assertEqual(len(self.c.get("api/cycles")["cycles"]), 1)
        self.assertFalse(self.c.get("api/hotspots")["history"])
        self.assertEqual(sum(l["files"] for l in self.c.get("api/stats")["languages"]), 25)
        hits = self.c.get("api/search", q="slugify")
        self.assertEqual(hits["symbols"][0]["path"], "pyapp/util.py")

    def test_bad_requests(self):
        with self.assertRaises(AssertionError):
            self.c.get("api/file", path="nope/missing.py")
        with self.assertRaises(AssertionError):
            self.c.get("api/graph", repo="elsewhere")
        with self.assertRaises(AssertionError):
            self.c.post("api/export", body=b"not a picture")

    def test_export_saves_png_to_out_dir(self):
        saved = self.c.post("api/export", body=PNG)
        path = Path(saved["path"])
        self.assertEqual(path.parent, self.app.cfg.out_dir())
        self.assertEqual(path.read_bytes(), PNG)
        self.assertTrue(path.name.startswith("shop-galaxy-"))

    def test_index_from_page(self):
        started = self.c.post("api/index", {"path": str(self.root), "force": True})
        job = self.app.jobs.get(started["job"])
        deadline = time.time() + 30
        while job.snapshot()["state"] == "running" and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(job.snapshot()["state"], "done")


if __name__ == "__main__":
    unittest.main()
