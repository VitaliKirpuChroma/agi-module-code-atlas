"""Tests for finding files, resolving imports, the graph algorithms and indexing: ranking, cycles, incremental runs and git churn."""

import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from app.atlas import Atlas
from app.db import Index
from app.graph import pagerank, shortest_cycle, strongly_connected
from app.indexer import Indexer
from app.model import Import
from app.resolve import Resolver
from app.walker import Ignore, list_files
from tests.fixture import FILES, git_commit_all, make_repo


class Temp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = make_repo(Path(self.tmp.name) / "repo")

    def tearDown(self):
        self.tmp.cleanup()


class Walker(Temp):
    def test_skips_vendored_build_and_ignored(self):
        found, source, _ = list_files(self.root, use_git=False)
        paths = {f.path for f in found}
        self.assertEqual(source, "walk")
        self.assertIn("pyapp/core.py", paths)
        self.assertIn("keep.gen.py", paths)
        for gone in ("node_modules/left-pad/index.js", "build/out.js", "ignored_dir/skip.py", "notes.gen.py"):
            self.assertNotIn(gone, paths)

    def test_extra_ignore_and_size_limit(self):
        found, _, too_big = list_files(self.root, use_git=False, extra_ignore=["java/*", "*.rb"], max_bytes=150)
        paths = {f.path for f in found}
        self.assertFalse(any(p.startswith("java/") or p.endswith(".rb") for p in paths))
        self.assertGreater(too_big, 0)

    def test_ignore_rules(self):
        ig = Ignore()
        ig.add_lines("", ["*.log", "/dist", "docs/**/draft.md", "!keep.log", "cache/"])
        self.assertTrue(ig.ignored("a/b/x.log", False))
        self.assertFalse(ig.ignored("keep.log", False))
        self.assertTrue(ig.ignored("dist", True))
        self.assertFalse(ig.ignored("src/dist", True))
        self.assertTrue(ig.ignored("docs/a/b/draft.md", False))
        self.assertTrue(ig.ignored("x/cache", True))
        self.assertFalse(ig.ignored("x/cache", False))


class Resolve(unittest.TestCase):
    def setUp(self):
        paths = ["pkg/__init__.py", "pkg/core.py", "pkg/sub/__init__.py", "pkg/sub/leaf.py", "src/app/main.ts",
                 "src/app/util/index.ts", "src/lib/x.ts", "internal/db/db.go", "internal/db/db_test.go", "cmd/main.go",
                 "rs/src/lib.rs", "rs/src/net/mod.rs", "rs/src/net/http.rs", "inc/vec.h", "c/vec.c",
                 "lib/shop/cart.rb", "app/Models/User.php", "j/com/acme/Util.java"]
        files = {"go.mod": "module example.com/x\n", "tsconfig.json": '{"compilerOptions": {"baseUrl": "src", "paths": {"#lib/*": ["lib/*"]}}}'}
        self.r = Resolver(paths, files.get, {"j/com/acme/Util.java": "com.acme"})

    def go(self, src, lang, spec, names=()):
        return self.r.resolve(src, lang, Import(spec, 1, list(names)))

    def test_python(self):
        self.assertEqual(self.go("pkg/sub/leaf.py", "python", "..core"), ["pkg/core.py"])
        self.assertEqual(self.go("pkg/core.py", "python", ".sub", ["leaf"]), ["pkg/sub/leaf.py"])
        self.assertEqual(self.go("x.py", "python", "pkg.sub.leaf"), ["pkg/sub/leaf.py"])
        self.assertEqual(self.go("x.py", "python", "json"), [])

    def test_typescript(self):
        self.assertEqual(self.go("src/app/main.ts", "typescript", "./util"), ["src/app/util/index.ts"])
        self.assertEqual(self.go("src/app/main.ts", "typescript", "#lib/x"), ["src/lib/x.ts"])
        self.assertEqual(self.go("src/app/main.ts", "typescript", "app/util"), ["src/app/util/index.ts"])
        self.assertEqual(self.go("src/app/main.ts", "typescript", "react"), [])

    def test_go_rust_c(self):
        self.assertEqual(self.go("cmd/main.go", "go", "example.com/x/internal/db"), ["internal/db/db.go"])
        self.assertEqual(self.go("rs/src/lib.rs", "rust", "mod net"), ["rs/src/net/mod.rs"])
        self.assertEqual(self.go("rs/src/lib.rs", "rust", "crate::net::http::Client"), ["rs/src/net/http.rs"])
        self.assertEqual(self.go("rs/src/net/mod.rs", "rust", "self::http"), ["rs/src/net/http.rs"])
        self.assertEqual(self.go("c/vec.c", "c", "vec.h"), ["inc/vec.h"])

    def test_ruby_php_java(self):
        self.assertEqual(self.r.resolve("lib/shop.rb", "ruby", Import("./shop/cart", 1, local=True)), ["lib/shop/cart.rb"])
        self.assertEqual(self.go("app/Http/C.php", "php", "App\\Models\\User"), ["app/Models/User.php"])
        self.assertEqual(self.go("j/com/acme/App.java", "java", "com.acme.Util"), ["j/com/acme/Util.java"])
        self.assertEqual(self.go("j/com/acme/App.java", "java", "com.acme.*"), ["j/com/acme/Util.java"])


class Graphs(unittest.TestCase):
    def test_pagerank_prefers_the_hub(self):
        edges = [("a", "hub", 1), ("b", "hub", 1), ("c", "hub", 1), ("hub", "d", 1)]
        ranks = pagerank(["a", "b", "c", "d", "hub"], edges)
        self.assertAlmostEqual(sum(ranks.values()), 1.0, places=6)
        self.assertEqual(max(ranks, key=ranks.get), "d")
        self.assertGreater(ranks["hub"], ranks["a"])
        personal = pagerank(["a", "b", "c", "d", "hub"], edges, personal={"a": 1})
        self.assertGreater(personal["a"], ranks["a"])

    def test_cycles(self):
        edges = [(1, 2), (2, 3), (3, 1), (3, 4), (5, 5), (6, 7), (7, 6)]
        comps = sorted(sorted(c) for c in strongly_connected(range(1, 8), edges))
        self.assertEqual(comps, [[1, 2, 3], [6, 7]])
        self.assertEqual(len(shortest_cycle([1, 2, 3], edges)), 3)


class Indexing(Temp):
    def setUp(self):
        super().setUp()
        self.db = Index(Path(self.tmp.name) / "atlas.db")
        self.atlas = Atlas(self.db)

    def tearDown(self):
        self.db.close()
        super().tearDown()

    def index(self, **kw):
        return Indexer(self.db, use_git=False, **kw).run(self.root)

    def rank(self):
        return {r["path"]: r["rank"] for r in self.db.rows("SELECT path, rank FROM files")}

    def test_first_index(self):
        s = self.index()
        self.assertEqual(s.files, 25)
        self.assertEqual(s.parsed, 25)
        self.assertEqual(s.cycles, 1)
        self.assertGreaterEqual(s.resolved, 15)
        self.assertEqual(set(s.languages), {"python", "typescript", "go", "rust", "ruby", "php", "java", "csharp", "c",
                                            "kotlin"})

    def test_ranking_sanity(self):
        self.index()
        r = self.rank()
        self.assertGreater(r["pyapp/core.py"], r["pyapp/cli.py"])
        self.assertGreater(r["pyapp/core.py"], r["tests/test_core.py"])
        self.assertGreater(r["web/src/api.ts"], r["web/src/index.ts"])
        self.assertGreater(r["internal/store/store.go"], r["cmd/shop/main.go"])
        self.assertGreater(r["java/src/main/java/com/acme/util/Strings.java"], r["kotlin/Repo.kt"])
        self.assertAlmostEqual(sum(r.values()), 1.0, places=5)

    def test_cycles_found(self):
        self.index()
        cycles = self.atlas.cycles(self.atlas.repo())
        self.assertEqual(len(cycles), 1)
        self.assertEqual(cycles[0]["files"], ["pyapp/core.py", "pyapp/util.py"])
        self.assertEqual(cycles[0]["cycle"][0], cycles[0]["cycle"][-1])

    def test_incremental_reindex(self):
        self.index()
        again = self.index()
        self.assertEqual((again.parsed, again.unchanged, again.removed), (0, 25, 0))
        cli = self.root / "pyapp" / "cli.py"
        cli.write_text(FILES["pyapp/cli.py"] + "\n\ndef extra_command():\n    return main([])\n", encoding="utf-8")
        later = time.time() + 5
        os.utime(cli, (later, later))
        (self.root / "native" / "vec.c").unlink()
        (self.root / "pyapp" / "new_mod.py").write_text("from .core import Engine\n\ndef fresh():\n    return Engine('x')\n",
                                                         encoding="utf-8")
        third = self.index()
        self.assertEqual((third.parsed, third.removed, third.files), (2, 1, 25))
        repo = self.atlas.repo()
        found, _ = self.atlas.find_symbols(repo, "extra_command")
        self.assertEqual(found[0]["path"], "pyapp/cli.py")
        self.assertFalse(self.db.rows("SELECT 1 FROM files WHERE path='native/vec.c'"))
        importers = [r["path"] for r in self.atlas.importers(self.atlas.file(repo, "pyapp/core.py"))]
        self.assertIn("pyapp/new_mod.py", importers)
        forced = Indexer(self.db, use_git=False).run(self.root, force=True)
        self.assertEqual(forced.parsed, 25)

    def test_symbol_search_without_fts(self):
        db = Index(":memory:", fts=False)
        Indexer(db, use_git=False).run(self.root)
        atlas = Atlas(db)
        found, _ = atlas.find_symbols(atlas.repo(), "mkengine")
        self.assertEqual(found[0]["name"], "make_engine")
        self.assertEqual(db.fts, "like")
        db.close()

    def test_dead_code_and_references(self):
        self.index()
        repo = self.atlas.repo()
        dead = {(d["name"], d["confidence"]) for d in self.atlas.dead_code(repo)}
        self.assertIn(("_orphan_helper", "high"), dead)
        self.assertIn(("unusedGoHelper", "high"), dead)
        self.assertNotIn("slugify", {n for n, _ in dead})
        self.assertNotIn("main", {n for n, _ in dead})
        uses, defs = self.atlas.references(repo, "slugify")
        self.assertEqual({u["path"] for u in uses}, {"pyapp/core.py"})
        self.assertEqual(defs[0]["path"], "pyapp/util.py")

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_git_churn_drives_hotspots(self):
        self.assertTrue(git_commit_all(self.root, "first"))
        core = self.root / "pyapp" / "core.py"
        for n in range(3):
            core.write_text(core.read_text(encoding="utf-8") + f"\n\ndef added_{n}():\n    return {n}\n", encoding="utf-8")
            self.assertTrue(git_commit_all(self.root, f"change {n}"))
        s = Indexer(self.db, churn_days=3650).run(self.root)
        self.assertTrue(s.git)
        self.assertEqual(s.source, "git")
        self.assertEqual(s.files, 25)
        rows, history = self.atlas.hotspots(self.atlas.repo())
        self.assertTrue(history)
        self.assertEqual(rows[0]["path"], "pyapp/core.py")
        self.assertEqual(rows[0]["commits"], 4)


if __name__ == "__main__":
    unittest.main()
