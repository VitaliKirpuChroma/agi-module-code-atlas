"""A small repository in many languages, written to a temp folder: imports that resolve, a Python import cycle, dead code, vendored and ignored folders."""

import os
import shutil
import subprocess
from pathlib import Path
from typing import Dict

FILES: Dict[str, str] = {
    ".gitignore": "ignored_dir/\n*.gen.py\n!keep.gen.py\n",
    "ignored_dir/skip.py": "def skipped():\n    return 1\n",
    "notes.gen.py": "def generated():\n    pass\n",
    "keep.gen.py": "def kept():\n    pass\n",
    "node_modules/left-pad/index.js": "module.exports = function leftPad() {}\n",
    "build/out.js": "function built() {}\n",
    "pyapp/__init__.py": "",
    "pyapp/core.py": '''"""The engine."""
from .util import slugify, Config


class Engine:
    """Runs jobs."""

    def __init__(self, name):
        self.name = slugify(name)
        self.config = Config()

    def run(self, jobs):
        for job in jobs:
            if job and self.config.enabled:
                yield self.step(job)

    def step(self, job):
        return job.upper()


def make_engine(name):
    return Engine(name)
''',
    "pyapp/util.py": '''import re


class Config:
    enabled = True


def slugify(text):
    return re.sub(r"\\W+", "-", text).strip("-").lower()


def _orphan_helper():
    return 42


def late_engine():
    from .core import Engine
    return Engine("late")
''',
    "pyapp/cli.py": '''import sys
from pyapp.core import make_engine


def main(argv=None):
    engine = make_engine("cli")
    return list(engine.run(argv or sys.argv[1:]))
''',
    "tests/test_core.py": '''from pyapp.core import Engine


def test_engine():
    assert Engine("A b").name == "a-b"
''',
    "tsconfig.json": '{\n  // paths for the web app\n  "compilerOptions": {"baseUrl": "web", "paths": {"@/*": ["src/*"]},},\n}\n',
    "web/src/index.ts": '''import { api, Client } from './api';
import { Button } from '@/components/Button';

export function start(root: HTMLElement): void {
  const c = new Client(`${location.origin}/v1`);
  root.append(Button({ label: `Go ${api.name}` }));
  c.get('/health');
}
''',
    "web/src/api.ts": '''export async function api(path: string): Promise<Response> {
  return fetch(path);
}

export class Client {
  constructor(private base: string) {}
  get(path: string) { return api(this.base + path); }
  private retry(n: number) { return n > 0 ? this.get('/') : null; }
}
''',
    "web/src/components/Button.tsx": '''import { api } from "../api";
export const Button = (props: { label: string }) => {
  return { tag: 'button', text: props.label, onClick: () => api('/click') };
};
''',
    "go.mod": "module example.com/shop\n\ngo 1.22\n",
    "cmd/shop/main.go": '''package main

import (
\t"fmt"

\t"example.com/shop/internal/store"
)

func main() {
\ts := store.New()
\tfmt.Println(s.Get("a"))
}
''',
    "internal/store/store.go": '''package store

// Store keeps items in memory.
type Store struct {
\titems map[string]int
\tc     *cache
}

// New makes an empty store.
func New() *Store { return &Store{items: map[string]int{}, c: newCache()} }

func (s *Store) Get(k string) int {
\tif v, ok := s.items[k]; ok {
\t\treturn v
\t}
\treturn s.c.size
}
''',
    "internal/store/cache.go": '''package store

type cache struct{ size int }

func newCache() *cache { return &cache{} }

func unusedGoHelper() int { return 7 }
''',
    "Cargo.toml": "[package]\nname = \"shop\"\n",
    "src/lib.rs": '''mod model;
use crate::model::User;

pub fn greet(u: &User) -> String {
    format!("hi {}", u.name)
}
''',
    "src/model.rs": '''pub struct User {
    pub name: String,
}

impl User {
    pub fn new(name: &str) -> Self { User { name: name.to_string() } }
}
''',
    "java/src/main/java/com/acme/App.java": '''package com.acme;

import com.acme.util.Strings;

public class App {
    public static void main(String[] args) {
        System.out.println(Strings.shout("hi"));
    }
}
''',
    "java/src/main/java/com/acme/util/Strings.java": '''package com.acme.util;

public final class Strings {
    public static String shout(String s) { return s.toUpperCase(); }
    private static String whisper(String s) { return s.toLowerCase(); }
}
''',
    "dotnet/Models/User.cs": '''namespace Acme.Models
{
    public class User
    {
        public string Name { get; set; }
        public string Display() => Name;
    }
}
''',
    "dotnet/Services/UserService.cs": '''using System;
using Acme.Models;

namespace Acme.Services
{
    public class UserService
    {
        public User Find(int id) { return new User(); }
    }
}
''',
    "kotlin/Repo.kt": '''package com.acme.data

class Repo(private val items: List<String>) {
    fun first(): String = items.first()
    private fun secret() { }
}
''',
    "native/vec.h": "#ifndef VEC_H\n#define VEC_H\nstruct vec { int x; int y; };\nint vec_dot(struct vec a, struct vec b);\n#endif\n",
    "native/vec.c": '#include "vec.h"\n#include <stdio.h>\n\nint vec_dot(struct vec a, struct vec b) {\n  return a.x * b.x + a.y * b.y;\n}\n',
    "ruby/lib/shop.rb": "require_relative 'shop/cart'\n\nmodule Shop\n  def self.start\n    Cart.new\n  end\nend\n",
    "ruby/lib/shop/cart.rb": "module Shop\n  class Cart\n    def total\n      0\n    end\n  end\nend\n",
    "php/app/Models/User.php": "<?php\nnamespace App\\Models;\n\nclass User {\n    public function name() { return 'x'; }\n}\n",
    "php/app/Http/Controller.php": "<?php\nnamespace App\\Http;\n\nuse App\\Models\\User;\n\nclass Controller {\n    public function show() { return new User(); }\n}\n",
}


def make_repo(root: Path) -> Path:
    root = Path(root)
    for rel, text in FILES.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    return root


def git_commit_all(root: Path, message: str) -> bool:
    git = shutil.which("git")
    if not git:
        return False
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.invalid", GIT_CONFIG_NOSYSTEM="1")
    run = lambda *a: subprocess.run([git, *a], cwd=str(root), env=env, capture_output=True, timeout=30)
    if not (root / ".git").exists():
        run("init", "-q")
    run("add", "-A")
    return run("-c", "commit.gpgsign=false", "commit", "-q", "-m", message).returncode == 0
