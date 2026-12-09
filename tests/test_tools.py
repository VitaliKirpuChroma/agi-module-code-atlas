"""Tests for every tool over MCP (a happy path and a bad input each), the repo map's budget, and the events sent to the AGI."""

import json
import tempfile
import unittest
from pathlib import Path

import main
from app.repomap import tokens
from kit import RecordingAgi
from kit.testing import Client, config, tool_problems
from tests.fixture import make_repo

HERE = Path(__file__).resolve().parent.parent


class Tools(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.root = make_repo(base / "shop")
        self.agi = RecordingAgi()
        self.app = main.build(config(base, HERE, churn_days="0", map_tokens="1024"), agi=self.agi)
        self.c = Client(self.app)

    def tearDown(self):
        self.app.service.db.close()
        self.tmp.cleanup()

    def index(self):
        return self.c.text("index_repo", {"path": str(self.root)})

    def test_tool_list_is_clean(self):
        self.assertEqual(tool_problems(self.app), [])
        names = [t["name"] for t in self.c.rpc("tools/list")["tools"]]
        self.assertEqual(names, ["index_repo", "get_repo_map", "find_symbol", "show_outline", "find_references",
                                 "show_dependencies", "find_hotspots", "find_dead_code", "get_stats", "get_job", "cancel_job"])
        reading = {t["name"] for t in self.c.rpc("tools/list")["tools"] if t["annotations"]["readOnlyHint"]}
        self.assertNotIn("index_repo", reading)
        self.assertIn("get_repo_map", reading)
        self.assertLess(len(json.dumps(self.app.tools.definitions())), 14000)

    def test_index_repo(self):
        text = self.index()
        self.assertIn("Indexed shop: 25 files", text)
        self.assertIn("1 import cycle", text)
        self.assertEqual(self.agi.types(), ["index_done", "cycles_found"])
        self.assertEqual(self.agi.events[0]["key"], str(self.root.resolve()))
        again = self.c.text("index_repo", {})
        self.assertIn("Parsed 0, unchanged 25", again)
        self.assertEqual(self.agi.types().count("cycles_found"), 1)

    def test_index_repo_bad_input(self):
        self.assertIn("Say which folder", self.c.error("index_repo", {}))
        self.assertIn("There is no folder", self.c.error("index_repo", {"path": str(self.root / "nope")}))
        self.assertIn("Nothing is indexed yet", self.c.error("get_repo_map", {}))

    def test_repo_map_respects_budget(self):
        self.index()
        top = self.app.service.db.value("SELECT path FROM files WHERE path NOT LIKE 'tests/%' ORDER BY rank DESC LIMIT 1")
        for budget in (256, 400, 800, 1500, 4000):
            result = self.c.call("get_repo_map", {"budget": budget})
            text = result["content"][0]["text"]
            self.assertLessEqual(tokens(text), budget, budget)
            self.assertIn(top, text)
        small = self.c.text("get_repo_map", {"budget": 256})
        big = self.c.text("get_repo_map", {"budget": 4000})
        self.assertGreater(len(big), len(small))
        self.assertIn("class Engine", big)
        self.assertIn("more files", small)
        self.assertNotIn("tests/test_core.py", big)

    def test_repo_map_focus_and_path(self):
        self.index()
        text = self.c.text("get_repo_map", {"budget": 600, "focus": ["web/src/index.ts"]})
        self.assertIn("around web/src/index.ts", text)
        first = text.split("\n\n", 1)[1].split("\n")[0]
        self.assertTrue(first.startswith("web/src/"), first)
        only = self.c.text("get_repo_map", {"path": "internal"})
        self.assertIn("internal/store/store.go", only)
        self.assertNotIn("pyapp/", only.split("\n\n", 1)[1])
        self.assertIn("None of", self.c.error("get_repo_map", {"focus": ["no_such_thing_anywhere"]}))
        self.assertIn("Nothing to map", self.c.error("get_repo_map", {"path": "nowhere"}))

    def test_find_symbol(self):
        self.index()
        text = self.c.text("find_symbol", {"query": "Engine.run"})
        self.assertIn("pyapp/core.py:12 | method | Engine.run", text)
        fuzzy = self.c.text("find_symbol", {"query": "mkeng"})
        self.assertIn("make_engine", fuzzy.split("\n")[2])
        kinds = self.c.text("find_symbol", {"query": "User", "kind": "class"})
        self.assertIn("dotnet/Models/User.cs", kinds)
        self.assertIn("'query' is required", self.c.error("find_symbol", {}))
        self.assertIn("No symbol like", self.c.error("find_symbol", {"query": "zzzqqqxxx"}))
        self.assertIn("must be one of", self.c.error("find_symbol", {"query": "x", "kind": "gadget"}))

    def test_show_outline(self):
        self.index()
        text = self.c.text("show_outline", {"path": "pyapp/core.py"})
        self.assertIn("class Engine", text)
        self.assertIn("def run(self, jobs)", text)
        self.assertIn("Runs jobs.", text)
        self.assertIn("pyapp/util.py", text)
        self.assertIn("core.py", self.c.text("show_outline", {"path": str(self.root / "pyapp" / "core.py")}))
        self.assertIn("Did you mean", self.c.error("show_outline", {"path": "pyapp/cor.py"}))

    def test_find_references(self):
        self.index()
        text = self.c.text("find_references", {"name": "make_engine"})
        self.assertIn("pyapp/cli.py", text)
        self.assertIn("Defined at: pyapp/core.py:21", text)
        self.assertIn("by name", text)
        self.assertIn("not used or defined", self.c.error("find_references", {"name": "nothing_named_this"}))

    def test_show_dependencies(self):
        self.index()
        text = self.c.text("show_dependencies", {"path": "pyapp/core.py"})
        self.assertIn("pyapp/util.py", text)
        self.assertIn("Imported by", text)
        self.assertIn("pyapp/cli.py", text)
        go = self.c.text("show_dependencies", {"path": "cmd/shop/main.go"})
        self.assertIn("internal/store/store.go", go)
        self.assertIn("External: fmt", go)
        cycles = self.c.text("show_dependencies", {"mode": "cycles"})
        self.assertIn("pyapp/core.py → pyapp/util.py → pyapp/core.py", cycles)
        self.assertIn("No import cycles through", self.c.text("show_dependencies", {"mode": "cycles", "path": "src/lib.rs"}))
        self.assertIn("Give path", self.c.error("show_dependencies", {}))

    def test_find_hotspots(self):
        self.index()
        text = self.c.text("find_hotspots", {"limit": 3})
        self.assertIn("size × complexity", text)
        self.assertIn("Pass offset=3", text)
        self.assertIn("must be at most", self.c.error("find_hotspots", {"limit": 1000}))

    def test_find_dead_code(self):
        self.index()
        text = self.c.text("find_dead_code", {"confidence": "high"})
        self.assertIn("_orphan_helper", text)
        self.assertIn("unusedGoHelper", text)
        self.assertNotIn("medium", text.split("\n", 1)[1])
        low = self.c.text("find_dead_code", {"confidence": "low", "limit": 100})
        self.assertIn("whisper", low)
        scoped = self.c.call("find_dead_code", {"path": "internal"})
        self.assertNotIn("_orphan_helper", scoped["content"][0]["text"])
        self.assertIn("must be one of", self.c.error("find_dead_code", {"confidence": "sure"}))

    def test_get_stats(self):
        self.index()
        text = self.c.text("get_stats", {"repo": "shop"})
        self.assertIn("shop", text)
        self.assertIn("25 files", text)
        self.assertIn("python", text)
        self.assertIn("No indexed repository matches", self.c.error("get_stats", {"repo": "elsewhere"}))


if __name__ == "__main__":
    unittest.main()
