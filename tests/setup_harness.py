"""The harness for the `setup` verb's tests (layer one of obsidian-vault-lifecycle D2 section 8: no Obsidian).

`FakeObsidian` stands in for the running app: it answers the tool's calls the way Obsidian and each plugin do,
by writing the same files (a plugin's data.json, a core plugin's <id>.json, app.json, snippets, LiveSync's
data.json) inside the fixture vault, so the tool's read-back from those files is exercised for real. Nothing here
starts Obsidian, reads a secret, or touches a real vault: every folder is a temporary one.
"""
import argparse
import copy
import importlib.util
import json
import os
import pathlib
import subprocess

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
BIN = ROOT / "bin" / "obsidian-vault-setup"
RULES = yaml.safe_load((ROOT / "tests" / "fixtures" / "sync-filter.yaml").read_text())["sync_filter"]

MANIFEST = {
    "always_on": ["window-title"],
    "profiles": {"core-only": {"plugins": []}},
    "plugins": {
        "window-title": {"source": "directory", "expected_author": "Window Author", "roster": True,
                         "settings": {"template": "{{vault}} · {{note}}"}},
        "track-changes": {"source": "directory", "expected_author": "TC Author", "roster": True,
                          "settings": {"localAuthorName": "John Randall", "panel": {"width": 320}}},
    },
    "core_settings": {"switcher": {"showAllFileTypes": True}},
    "excluded_files": ["node_modules"],
    "brat_auto_update": False,
    "sync_filter": RULES,
}


def load_tool():
    spec = importlib.util.spec_from_loader("ovs_setup", loader=None)
    mod = importlib.util.module_from_spec(spec)
    mod.__file__ = str(BIN)
    exec(compile(BIN.read_text(), str(BIN), "exec"), mod.__dict__)
    return mod


def deep_merge(target, source):
    for key, value in source.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            deep_merge(target[key], value)
        else:
            target[key] = copy.deepcopy(value)


def read_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f)


class FakeObsidian:
    """The app, as far as the tool can see it. `calls` lists every write-shaped call, so a test can say "this run
    wrote nothing"."""

    def __init__(self, tool, monkeypatch, livesync_version=None):
        self.tool = tool
        self.registered = {}      # path -> name
        self.open = set()         # paths whose window is open
        self.front = None
        self.calls = []
        self.fail = {}            # call name -> exception to raise (a cut-off run)
        self.livesync_version = livesync_version
        m = monkeypatch
        m.setattr(tool, "obsidian_running", lambda: True)
        m.setattr(tool, "registered_vaults", self.registered_vaults)
        m.setattr(tool, "register_vault", self.register_vault)
        m.setattr(tool, "window_open", lambda path: os.path.realpath(path) in self.open)
        m.setattr(tool, "front_vault_name", lambda name: self.front)
        m.setattr(tool, "print_preflight", lambda path: [])
        m.setattr(tool, "installed_plugins", self.installed_plugins)
        m.setattr(tool, "enabled_plugins", self.enabled_plugins)
        m.setattr(tool, "plugin_info", lambda name, pid: {"author": MANIFEST["plugins"].get(pid, {}).get("expected_author", "?")})
        m.setattr(tool, "cli", self.cli)
        m.setattr(tool, "wait_for_install", lambda name, pid, seconds=90: pid in self.installed_plugins(name))
        m.setattr(tool, "brat_registered", lambda path, repo: True)
        m.setattr(tool, "apply_settings", self.apply_settings)
        m.setattr(tool, "apply_core_settings", self.apply_core_settings)
        m.setattr(tool, "apply_excluded_files", self.apply_excluded_files)
        m.setattr(tool, "apply_snippet", self.apply_snippet)
        m.setattr(tool, "bookmark_bases", lambda name, path: [])
        m.setattr(tool, "watchbill_dropdown", lambda path: None)
        m.setattr(tool, "brat_plugins_present", lambda manifest, name, path: False)
        m.setattr(tool, "livesync_write", self.livesync_write)
        m.setattr(tool.time, "sleep", lambda s: None)

    # -- helpers for the tests
    def path_of(self, name):
        return next(p for p, n in self.registered.items() if n == name)

    def obsidian_dir(self, name):
        return os.path.join(self.path_of(name), ".obsidian")

    def writes(self):
        return [c for c in self.calls if c[0] != "read"]

    def _maybe_fail(self, what):
        if what in self.fail:
            raise self.fail.pop(what)

    # -- the app
    def registered_vaults(self):
        names = {}
        for path, name in self.registered.items():
            names.setdefault(name, set()).add(path)
        return names

    def register_vault(self, path, name):
        self._maybe_fail("register_vault")
        self.calls.append(("register", path))
        self.registered[path] = name
        self.open.add(path)
        self.front = name
        os.makedirs(os.path.join(path, ".obsidian"), exist_ok=True)
        return None

    def add_vault(self, path, front=True):
        """A vault that is registered and open already (a half-set-up or a proper one)."""
        path = os.path.realpath(path)
        self.registered[path] = os.path.basename(path)
        self.open.add(path)
        if front:
            self.front = os.path.basename(path)
        os.makedirs(os.path.join(path, ".obsidian"), exist_ok=True)

    def installed_plugins(self, name):
        folder = os.path.join(self.obsidian_dir(name), "plugins")
        out = {}
        if os.path.isdir(folder):
            for pid in os.listdir(folder):
                m = read_json(os.path.join(folder, pid, "manifest.json"))
                if m:
                    out[pid] = m.get("version")
        return out

    def enabled_plugins(self, name):
        return set(read_json(os.path.join(self.obsidian_dir(name), "community-plugins.json"), []))

    def _set_enabled(self, name, pid, on):
        path = os.path.join(self.obsidian_dir(name), "community-plugins.json")
        cur = read_json(path, [])
        if on and pid not in cur:
            cur.append(pid)
        if not on and pid in cur:
            cur.remove(pid)
        write_json(path, cur)

    def install(self, name, pid, version="1.0.0", data=None):
        write_json(os.path.join(self.obsidian_dir(name), "plugins", pid, "manifest.json"), {"id": pid, "version": version})
        if data is not None:
            write_json(os.path.join(self.obsidian_dir(name), "plugins", pid, "data.json"), data)

    def cli(self, *args, vault=None, timeout=60):
        cmd = args[0] if args else ""
        if cmd == "plugins:restrict":
            if len(args) > 1:
                self.calls.append(("restrict", args[1]))
            return "off"
        if cmd == "plugin:install":
            pid = args[1].split("=", 1)[1]
            self.calls.append(("install", pid))
            self.install(vault, pid)
            return "Installed"
        if cmd in ("plugin:enable", "plugin:disable"):
            pid = args[1].split("=", 1)[1]
            self.calls.append((cmd, pid))
            self._set_enabled(vault, pid, cmd == "plugin:enable")
            return ""
        self.calls.append(("read", args))
        return ""

    def apply_settings(self, name, pid, settings, hook=None):
        self._maybe_fail("apply_settings")
        self.calls.append(("plugin-settings", pid, copy.deepcopy(settings)))
        path = os.path.join(self.obsidian_dir(name), "plugins", pid, "data.json")
        data = read_json(path, {})
        deep_merge(data, settings)
        write_json(path, data)
        self._maybe_fail("after_apply_settings")
        return "OK " + json.dumps(settings)

    def apply_core_settings(self, name, pid, settings):
        self.calls.append(("core-settings", pid, copy.deepcopy(settings)))
        path = os.path.join(self.obsidian_dir(name), f"{pid}.json")
        data = read_json(path, {})
        data.update(settings)
        write_json(path, data)
        return "OK " + json.dumps(settings)

    def apply_excluded_files(self, name, filters):
        path = os.path.join(self.obsidian_dir(name), "app.json")
        data = read_json(path, {})
        cur = data.get("userIgnoreFilters") or []
        added = [f for f in filters if f not in cur]
        if added:
            self.calls.append(("excluded-files", added))
            data["userIgnoreFilters"] = cur + added
            write_json(path, data)
        return "OK " + json.dumps({"added": len(added), "total": len(cur) + len(added), "cache": 0}).replace(" ", "")

    def apply_snippet(self, name, entry, enable_existing=True):
        path = os.path.join(self.obsidian_dir(name), "snippets", entry["name"] + ".css")
        had = os.path.exists(path)
        if not had:
            self.calls.append(("snippet", entry["name"]))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, "w").write("/* */")
        return "OK " + json.dumps({"written": not had}).replace(" ", "")

    def livesync_write(self, name, settings):
        self._maybe_fail("livesync_write")
        self.calls.append(("livesync", copy.deepcopy(settings)))
        path = os.path.join(self.obsidian_dir(name), "plugins", "obsidian-livesync", "data.json")
        data = read_json(path, {})
        data.update(settings)
        write_json(path, data)
        return "OK"


def args(folder, **over):
    base = dict(folder=str(folder), no_sync=True, adopt_defaults=False, profile="core-only", git_root=False,
                open=False, launch=False, notify=False)
    base.update(over)
    return argparse.Namespace(**base)


RECORD = """---
type: "vault"
vault: "{name}"
home: "{home}"
kind: "watchbill-home"
policy: "{policy}"
want_mel_present: "on"
filter_extra: {extra}
filter_code: "exclude"
state: "incomplete"
---

# {name}

Vault record of obsidian-vault-lifecycle (D1.1 section 1).

## Log

- 2026-11-15 12:24 EST, a test: made
"""


def write_record(records, tool, home, policy="default", extra="[]"):
    path = os.path.join(records, tool.record_slug(home) + ".md")
    with open(path, "w") as f:
        f.write(RECORD.format(name=os.path.basename(home), home=home, policy=policy, extra=extra))
    return path


def git(folder, *argv):
    return subprocess.run(["git", "-C", str(folder)] + list(argv), capture_output=True, text=True, check=True).stdout


# ---- LiveSync's own parsing, cut from a real bundle at test time (round 7)

def livesync_bundle():
    """A LiveSync main.js on this Mac: $OBSIDIAN_LIVESYNC_BUNDLE, else the first vault in Obsidian's list that has the
    plugin. None when there is none (the tests that need it skip with that reason)."""
    explicit = os.environ.get("OBSIDIAN_LIVESYNC_BUNDLE")
    if explicit:
        return explicit if os.path.exists(explicit) else None
    try:
        with open(os.path.expanduser("~/Library/Application Support/obsidian/obsidian.json")) as f:
            vaults = json.load(f).get("vaults", {}).values()
    except (OSError, ValueError):
        return None
    for v in vaults:
        path = os.path.join(v.get("path", ""), ".obsidian", "plugins", "obsidian-livesync", "main.js")
        if os.path.exists(path):
            return path
    return None


def bundle_functions(path):
    """parseCustomRegExp, parseCustomRegExpList and CustomRegExp, cut verbatim from the bundle, as one script."""
    text = open(path, encoding="utf-8").read()
    a = text.index("function parseCustomRegExp(")
    one = text[a:text.index("function isValidRegExp", a)]
    b = text.index("function parseCustomRegExpList(")
    two = text[b:text.index("function constructCustomRegExpList", b)]
    c = text.index("CustomRegExp=class{")
    depth, i = 0, text.index("{", c)
    while True:
        depth += {"{": 1, "}": -1}.get(text[i], 0)
        if depth == 0:
            break
        i += 1
    three = text[c:i + 1]
    return "const __publicField=(o,k,v)=>(o[k]=v,v);let CustomRegExp;" + one + two + three + ";"


def run_livesync_parse(prelude, cases):
    """For each (list, flags, paths): which paths the list ignores, or "error" when it does not parse, using the
    parseCustomRegExpList the prelude defines."""
    import shutil as _shutil
    node = _shutil.which("node")
    script = prelude + r"""
const cases = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const out = cases.map(([list, flags, paths]) => {
  try { const c = parseCustomRegExpList(list, flags, "|[]|"); return paths.map(p => c.some(r => r.test(p))); }
  catch (e) { return "error"; }
});
process.stdout.write(JSON.stringify(out));
"""
    out = subprocess.run([node, "-e", script], input=json.dumps(cases), capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


# ---- Obsidian's normalizePath, cut from the installed app bundle at test time (round 8)

def obsidian_bundle():
    """The newest Obsidian app bundle on this Mac (an update in Obsidian's support folder, else the app's own), or
    None; $OBSIDIAN_APP_BUNDLE overrides."""
    import glob
    explicit = os.environ.get("OBSIDIAN_APP_BUNDLE")
    if explicit:
        return explicit if os.path.exists(explicit) else None
    updates = sorted(glob.glob(os.path.expanduser("~/Library/Application Support/obsidian/obsidian-*.asar")))
    for path in reversed(updates):
        return path
    app = "/Applications/Obsidian.app/Contents/Resources/obsidian.asar"
    return app if os.path.exists(app) else None


def obsidian_normalize_function(path):
    """normalizePath and the two functions it calls, cut verbatim from the bundle, defining obsidianNormalizePath."""
    import re as _re
    text = open(path, "rb").read().decode("utf-8", "replace")
    m = _re.search(r'function (\w+)\(o\)\{return (\w+)\((\w+)\(o\)\)\.normalize\("NFC"\)\}', text)
    if not m:
        return None
    outer, space_fn, slash_fn = m.groups()
    slash = _re.search(r"function " + _re.escape(slash_fn) + r"\(o\)\{return .*?,o\}", text[m.start() - 2000:m.end() + 2000])
    space = _re.search(r"var (\w+)=/\\u00A0\|\\u202F/g;function " + _re.escape(space_fn) + r"\(o\)\{return o\.replace\(\1,\" \"\)\}", text)
    if not slash or not space:
        return None
    return space.group(0) + ";" + slash.group(0) + ";" + m.group(0) + f";const obsidianNormalizePath={outer};"


def judge_in_both_forms(livesync_prelude, normalize_prelude, cases):
    """For each (list, flags, paths): whether the list keeps out each path both as it is on disk and as Obsidian
    names it (normalizePath), with LiveSync's parsing."""
    import shutil as _shutil
    node = _shutil.which("node")
    script = livesync_prelude + normalize_prelude + r"""
const cases = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const out = cases.map(([list, flags, paths]) => {
  try { const c = parseCustomRegExpList(list, flags, "|[]|");
        return paths.map(p => c.some(r => r.test(p)) && c.some(r => r.test(obsidianNormalizePath(p)))); }
  catch (e) { return "error"; }
});
process.stdout.write(JSON.stringify(out));
"""
    out = subprocess.run([node, "-e", script], input=json.dumps(cases), capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)
