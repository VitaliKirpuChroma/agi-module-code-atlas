"""Tests for the parsers: masking, and the symbols, imports and names each language parser finds."""

import unittest

from app.parsers import parse
from app.parsers.mask import mask


def names(parsed, kind=None):
    return [(s.parent + "." if s.parent else "") + s.name for s in parsed.symbols if kind is None or s.kind == kind]


class Masking(unittest.TestCase):
    def test_keeps_length_and_lines(self):
        text = 'a = "x // not a comment" // real\n/* block\n comment */ b = \'y\'\n'
        code, plain = mask(text, "javascript")
        self.assertEqual(len(code), len(text))
        self.assertEqual(code.count("\n"), text.count("\n"))
        self.assertNotIn("real", code)
        self.assertNotIn("not a comment", code)
        self.assertIn("not a comment", plain)
        self.assertNotIn("block", plain)

    def test_template_interpolation_stays_code(self):
        code, _ = mask("const t = `a ${use(b)} c ${x ? `in ${deep}` : 'z'}`;", "typescript")
        self.assertIn("use(b)", code)
        self.assertIn("deep", code)
        self.assertNotIn(" a ", code.split("`")[1][:3])

    def test_rust_lifetimes_are_not_strings(self):
        code, _ = mask("fn f<'a>(x: &'a str) -> char { 'z' }", "rust")
        self.assertIn("fn f<'a>(x: &'a str)", code)


class Python(unittest.TestCase):
    SRC = '''"""Doc."""
import os
from .models import User, Role
from . import util
__all__ = ["Store"]
LIMIT = 3

class Store(Base):
    """Keeps users."""
    def get(self, key: str) -> User:
        if key and os.path.exists(key):
            return util.load(key)

    @property
    def size(self): return 0

def helper():
    Store().get("x")
'''

    def test_symbols_signatures_docs(self):
        p = parse(self.SRC, "python")
        self.assertEqual(names(p), ["LIMIT", "Store", "Store.get", "Store.size", "helper"])
        get = next(s for s in p.symbols if s.name == "get")
        self.assertEqual(get.signature, "def get(self, key: str) -> User")
        self.assertEqual((get.line, get.end_line), (10, 12))
        self.assertEqual(next(s for s in p.symbols if s.name == "Store").doc, "Keeps users.")
        self.assertIn("@property", next(s for s in p.symbols if s.name == "size").flags)
        self.assertFalse(next(s for s in p.symbols if s.name == "helper").exported)

    def test_imports_and_uses(self):
        p = parse(self.SRC, "python")
        self.assertEqual([(i.spec, i.names) for i in p.imports], [("os", []), (".models", ["User", "Role"]), (".", ["util"])])
        self.assertIn("Store", p.refs)
        self.assertIn("get", p.refs)
        self.assertGreaterEqual(p.complexity, 2)

    def test_broken_python_falls_back(self):
        p = parse("def ok(:\n    pass\nclass Thing:\n    def m(self):\n        pass\n", "python")
        self.assertEqual(names(p), ["ok", "Thing", "Thing.m"])


class Curly(unittest.TestCase):
    def test_typescript(self):
        p = parse('''import { a } from './a';
const b = require("b");
export interface Shape { area(): number; }
export class Circle extends Base {
  #r = 1;
  area(): number { if (x) { return 1 } return 2; }
  private static helper(o: {x: number}) { return "}" }
  onClick = (e) => { log(e) }
}
export const make = async (r: number) => { return new Circle(r) }
export function area({a}: Opts) { return a }
export type Id = string;
''', "typescript")
        self.assertEqual(names(p), ["Shape", "Circle", "Circle.area", "Circle.helper", "Circle.onClick", "make", "area", "Id"])
        self.assertEqual([i.spec for i in p.imports], ["./a", "b"])
        circle = next(s for s in p.symbols if s.name == "Circle")
        self.assertEqual((circle.line, circle.end_line), (4, 9))
        self.assertFalse(next(s for s in p.symbols if s.name == "helper").exported)

    def test_javascript_iife(self):
        p = parse("(function () {\n  function inner() {}\n  const arrow = () => 1;\n})();\n", "javascript")
        self.assertEqual(names(p), ["inner", "arrow"])

    def test_go(self):
        p = parse('''package store

import (
    "fmt"
    st "example.com/app/state"
)

// Store keeps things.
type Store struct {
    m map[string]int
}

func New() *Store { return &Store{} }

func (s *Store) Get(k string) int {
    fmt.Println("}")
    return 0
}
''', "go")
        self.assertEqual(p.package, "store")
        self.assertEqual(names(p), ["Store", "New", "Store.Get"])
        self.assertEqual(next(s for s in p.symbols if s.name == "Store").doc, "Store keeps things.")
        self.assertEqual([i.spec for i in p.imports], ["fmt", "example.com/app/state"])
        self.assertEqual(next(s for s in p.symbols if s.name == "Get").end_line, 18)

    def test_java_kotlin_csharp(self):
        java = parse("package com.acme;\nimport com.acme.util.Strings;\npublic class Svc {\n  public Svc() {}\n"
                     "  @Override\n  public String name(int i) { return \"x\"; }\n}\n", "java")
        self.assertEqual(names(java), ["Svc", "Svc.Svc", "Svc.name"])
        self.assertEqual(java.package, "com.acme")
        self.assertTrue(java.imports[0].local)
        kt = parse("package a.b\nclass Repo(val x: Int) {\n    fun load(): Int = x\n    private fun hide() {}\n}\n"
                   "fun String.shout() = uppercase()\n", "kotlin")
        self.assertEqual(names(kt), ["Repo", "Repo.load", "Repo.hide", "String.shout"])
        cs = parse("using System;\nnamespace Acme.Web {\n  public class Api {\n    public int Get(int id) => id;\n  }\n}\n",
                   "csharp")
        self.assertEqual(names(cs), ["Api", "Api.Get"])
        self.assertEqual(cs.package, "Acme.Web")

    def test_rust(self):
        p = parse('''use crate::model::{User, Role as R};
mod util;
pub struct Store<'a> { items: Vec<&'a str> }
impl<'a> Store<'a> {
    pub fn new() -> Self { Store { items: vec![] } }
    fn get(&self) -> usize { self.items.len() }
}
pub trait Named {
    fn name(&self) -> String;
}
''', "rust")
        self.assertEqual(names(p), ["util", "Store", "Store", "Store.new", "Store.get", "Named", "Named.name"])
        self.assertEqual(sorted(i.spec for i in p.imports), ["crate::model::Role", "crate::model::User", "mod util"])

    def test_c_and_cpp(self):
        p = parse('#include "store.h"\n#include <vector>\nnamespace app {\nclass Store {\n public:\n  int get(int k) const;\n};\n'
                  'int Store::get(int k) const {\n  return k;\n}\nstatic int helper(int a,\n                  int b) {\n  return a + b;\n}\n}\n',
                  "cpp")
        self.assertEqual(names(p), ["Store", "Store.get", "Store.get", "helper"])
        self.assertEqual([(i.spec, i.local) for i in p.imports], [("store.h", True), ("vector", False)])
        self.assertFalse(next(s for s in p.symbols if s.name == "helper").exported)

    def test_ruby_and_php(self):
        rb = parse("require 'json'\nrequire_relative 'models/user'\nmodule App\n  class Svc < Base\n    def find(id)\n"
                   "      id\n    end\n    private\n    def hide; end\n  end\nend\n", "ruby")
        self.assertEqual(names(rb), ["App", "App.Svc", "Svc.find", "Svc.hide"])
        self.assertFalse(next(s for s in rb.symbols if s.name == "hide").exported)
        self.assertEqual([i.spec for i in rb.imports], ["json", "./models/user"])
        php = parse("<?php\nnamespace App\\Http;\nuse App\\Models\\User;\nclass Ctl {\n  use Loggable;\n"
                    "  public function show() { return 1; }\n}\n", "php")
        self.assertEqual(names(php), ["Ctl", "Ctl.show"])
        self.assertEqual([i.spec for i in php.imports], ["App\\Models\\User"])

    def test_names_used_skip_the_definition(self):
        p = parse("function once() {}\nfunction twice() { once(); }\nconst s = 'twice';\n", "javascript")
        self.assertEqual(p.refs.get("once"), [2])
        self.assertEqual(p.refs.get("twice"), [3])

    def test_unknown_language(self):
        self.assertEqual(parse("anything", "cobol").symbols, [])


if __name__ == "__main__":
    unittest.main()
