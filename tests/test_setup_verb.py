"""The `setup` verb end to end against a fake Obsidian (obsidian-vault-lifecycle D2 sections 2 and 8, layer one;
build cycle remake-1, gates G2, G4, G5): the last-written rule (written, kept, adopted, adopt-defaults, lost record,
cut off between intent and write), idempotence (a second run plans no change), a run cut off after each stage, two
writers on one record, the stops, the record, and no watchbill. Run: python3 -m pytest tests/ (no Obsidian).
"""
import json
import multiprocessing
import os
import re
import shutil
import subprocess

import pytest
import yaml

from setup_harness import MANIFEST, FakeObsidian, args, git, load_tool, read_json, write_json, write_record


@pytest.fixture
def tool():
    return load_tool()


@pytest.fixture
def env(tool, tmp_path, monkeypatch):
    """A temporary records folder, lock folder and defaults file; no commit; no global git config."""
    records = tmp_path / "records"
    records.mkdir()
    manifest = tmp_path / "defaults.yaml"
    manifest.write_text(yaml.safe_dump(MANIFEST, allow_unicode=True))
    monkeypatch.setattr(tool, "MANIFEST", str(manifest))
    monkeypatch.setenv("OBSIDIAN_VAULT_SETUP_RECORDS", str(records))
    monkeypatch.setenv("VAULT_LIFECYCLE_LOCK_DIR", str(tmp_path / "locks"))
    monkeypatch.setenv("VAULT_LIFECYCLE_NO_COMMIT", "1")
    monkeypatch.setenv("VAULT_LIFECYCLE_NOW", "2026-12-10T15:00:00-05:00")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    return {"records": str(records), "tmp": tmp_path}


@pytest.fixture
def app(tool, monkeypatch):
    return FakeObsidian(tool, monkeypatch)


def vault(env, name="v"):
    path = env["tmp"] / name
    (path / "notes").mkdir(parents=True, exist_ok=True)
    (path / "notes" / "a.md").write_text("# a\n")
    return os.path.realpath(path)


def record_of(tool, env, home):
    path = os.path.join(env["records"], tool.record_slug(home) + ".md")
    fm, body = tool.parse_record(open(path).read())
    return fm, tool.read_setup_block(body), body


def run(tool, path, capsys, **over):
    code = tool.run_setup(path, args(path, **over))
    return code, capsys.readouterr().out


def data_json(path, pid):
    return read_json(os.path.join(path, ".obsidian", "plugins", pid, "data.json"), {})


# ---- idempotence on the three fixture vaults (G2)

def test_empty_folder_is_registered_set_up_and_a_second_run_plans_no_change(tool, env, app, capsys):
    path = vault(env)
    write_record(env["records"], tool, path)
    code, out = run(tool, path, capsys)
    assert code == 0, out
    assert ("register", path) in app.calls
    assert data_json(path, "window-title")["template"] == "{{vault}} · {{note}}"
    assert "window-title" in app.enabled_plugins("v")
    app.calls.clear()
    code, out = run(tool, path, capsys)
    assert code == 0, out
    assert app.writes() == [], app.writes()
    assert "no change: the vault is set up as the defaults say" in out


def test_half_set_up_vault_is_finished_and_a_second_run_plans_no_change(tool, env, app, capsys):
    path = vault(env)
    write_record(env["records"], tool, path)
    app.add_vault(path)
    app.install("v", "window-title", data={"template": "{{vault}} · {{note}}"})   # one plugin there, nothing else
    code, out = run(tool, path, capsys)
    assert code == 0, out
    assert ("install", "track-changes") in app.calls
    assert ("register", path) not in app.calls
    assert not any(c[0] == "plugin-settings" and c[1] == "window-title" for c in app.calls)  # already the default
    app.calls.clear()
    code, out = run(tool, path, capsys)
    assert app.writes() == [] and "no change" in out


def test_proper_vault_changes_nothing_and_says_so(tool, env, app, capsys):
    path = vault(env)
    write_record(env["records"], tool, path)
    run(tool, path, capsys)
    record_before = open(os.path.join(env["records"], tool.record_slug(path) + ".md")).read()
    app.calls.clear()
    code, out = run(tool, path, capsys)
    assert code == 0 and app.writes() == [] and "no change" in out
    assert open(os.path.join(env["records"], tool.record_slug(path) + ".md")).read() == record_before


# ---- the last-written rule

def test_written_an_absent_setting_is_written_recorded_and_read_back(tool, env, app, capsys):
    path = vault(env)
    write_record(env["records"], tool, path)
    run(tool, path, capsys)
    _fm, block, _ = record_of(tool, env, path)
    assert block["last_written"]["plugin:track-changes:localAuthorName"] == "John Randall"
    assert block["last_written"]["plugin:track-changes:panel.width"] == 320
    assert block["last_written"]["core:switcher:showAllFileTypes"] is True
    assert block["pending"] == {}


def test_kept_a_value_set_by_hand_is_kept_and_reported_once(tool, env, app, capsys):
    path = vault(env)
    write_record(env["records"], tool, path)
    run(tool, path, capsys)
    tc = data_json(path, "track-changes")
    tc["localAuthorName"] = "Somebody Else"   # a person changes it in Obsidian
    write_json(os.path.join(path, ".obsidian/plugins/track-changes/data.json"), tc)
    app.calls.clear()
    code, out = run(tool, path, capsys)
    assert "kept: set by hand: plugin:track-changes:localAuthorName" in out
    assert data_json(path, "track-changes")["localAuthorName"] == "Somebody Else"
    assert not any(c[0] == "plugin-settings" for c in app.calls)
    _fm, block, body = record_of(tool, env, path)
    assert block["kept_by_hand"]["plugin:track-changes:localAuthorName"] == "Somebody Else"
    assert body.count("kept: set by hand: plugin:track-changes:localAuthorName") == 1
    code, out = run(tool, path, capsys)   # the third run reports nothing new
    _fm, _block, body = record_of(tool, env, path)
    assert body.count("kept: set by hand: plugin:track-changes:localAuthorName") == 1
    assert "kept: set by hand" not in out


def test_adopted_a_value_already_equal_to_the_default_is_recorded_not_written(tool, env, app, capsys):
    path = vault(env)
    write_record(env["records"], tool, path)
    app.add_vault(path)
    app.install("v", "track-changes", data={"localAuthorName": "John Randall", "panel": {"width": 320}})
    code, out = run(tool, path, capsys)
    assert "adopted: plugin:track-changes:localAuthorName already holds the default" in out
    assert not any(c[0] == "plugin-settings" and c[1] == "track-changes" for c in app.calls)
    _fm, block, _ = record_of(tool, env, path)
    assert block["last_written"]["plugin:track-changes:localAuthorName"] == "John Randall"


def test_first_run_on_an_old_vault_keeps_every_existing_value(tool, env, app, capsys):
    path = vault(env)
    write_record(env["records"], tool, path)
    app.add_vault(path)
    app.install("v", "track-changes", data={"localAuthorName": "Old Name"})
    code, out = run(tool, path, capsys)
    assert data_json(path, "track-changes")["localAuthorName"] == "Old Name"
    assert data_json(path, "track-changes")["panel"] == {"width": 320}      # the absent one is written


def test_adopt_defaults_writes_over_values_set_by_hand(tool, env, app, capsys):
    path = vault(env)
    write_record(env["records"], tool, path)
    app.add_vault(path)
    app.install("v", "track-changes", data={"localAuthorName": "Old Name"})
    code, out = run(tool, path, capsys, adopt_defaults=True)
    assert data_json(path, "track-changes")["localAuthorName"] == "John Randall"
    assert "written (--adopt-defaults): plugin:track-changes:localAuthorName" in out


def test_the_default_changed_a_value_the_tool_wrote_is_written_again(tool, env, app, capsys, monkeypatch):
    path = vault(env)
    write_record(env["records"], tool, path)
    run(tool, path, capsys)
    MANIFEST_2 = json.loads(json.dumps(MANIFEST))
    MANIFEST_2["plugins"]["track-changes"]["settings"]["localAuthorName"] = "J. Randall"
    with open(tool.MANIFEST, "w") as f:
        yaml.safe_dump(MANIFEST_2, f, allow_unicode=True)
    code, out = run(tool, path, capsys)
    assert data_json(path, "track-changes")["localAuthorName"] == "J. Randall"
    assert "written (the default changed)" in out


def test_lost_record_every_present_value_counts_as_set_by_hand(tool, env, app, capsys):
    path = vault(env)
    rec = write_record(env["records"], tool, path)
    run(tool, path, capsys)
    tc = data_json(path, "track-changes")
    tc["localAuthorName"] = "Somebody Else"
    write_json(os.path.join(path, ".obsidian/plugins/track-changes/data.json"), tc)
    write_record(env["records"], tool, path)     # the record is rewritten without its Setup state: lost
    app.calls.clear()
    code, out = run(tool, path, capsys)
    assert data_json(path, "track-changes")["localAuthorName"] == "Somebody Else"
    assert not any(c[0] == "plugin-settings" for c in app.calls)
    assert "kept: set by hand: plugin:track-changes:localAuthorName" in out
    assert rec


def test_cut_off_between_intent_and_write_the_next_run_writes(tool, env, app, capsys):
    path = vault(env)
    write_record(env["records"], tool, path)
    app.add_vault(path)
    app.install("v", "track-changes")
    app.fail["apply_settings"] = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        tool.run_setup(path, args(path))
    _fm, block, _ = record_of(tool, env, path)
    assert block["pending"] == {"enabled:window-title": True, "plugin:window-title:template": "{{vault}} · {{note}}"}, \
        "the intent is on the record before the write"
    assert block["stages"]["1-vault"] == "done" and block["stages"]["2-defaults"] == "started"   # the stage marks
    assert "template" not in data_json(path, "window-title")   # cut off before the write
    code, out = run(tool, path, capsys)
    assert code == 0, out
    _fm, block, _ = record_of(tool, env, path)
    assert block["pending"] == {}
    assert data_json(path, "track-changes")["localAuthorName"] == "John Randall"
    assert block["last_written"]["plugin:track-changes:localAuthorName"] == "John Randall"


def test_cut_off_after_the_write_before_the_read_back_the_next_run_finishes_it(tool, env, app, capsys):
    path = vault(env)
    write_record(env["records"], tool, path)
    app.add_vault(path)
    app.install("v", "track-changes")
    app.fail["after_apply_settings"] = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        tool.run_setup(path, args(path))
    app.calls.clear()
    code, out = run(tool, path, capsys)
    _fm, block, _ = record_of(tool, env, path)
    assert block["pending"] == {}
    assert block["last_written"]["plugin:window-title:template"] == "{{vault}} · {{note}}"
    assert "kept: set by hand" not in out   # the tool's own write is not mistaken for a person's


# ---- a run cut off after each stage, then run again

@pytest.mark.parametrize("where", ["register_vault", "apply_settings", "livesync_write"])
def test_a_run_cut_off_at_each_stage_finishes_on_the_next_run(tool, env, app, capsys, where):
    path = vault(env)
    write_record(env["records"], tool, path)
    if where != "register_vault":
        app.add_vault(path)
    if where == "livesync_write":
        app.install("v", "obsidian-livesync", version="1.0.50", data={"syncIgnoreRegEx": ""})
        app._set_enabled("v", "obsidian-livesync", True)
    app.fail[where] = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        tool.run_setup(path, args(path))
    code, out = run(tool, path, capsys)
    assert code == 0, out
    app.calls.clear()
    code, out = run(tool, path, capsys)
    assert app.writes() == [] and "no change" in out


# ---- stage 3 through LiveSync's own settings call

def livesync_vault(tool, env, app, version="1.0.50", current="", enabled=True):
    path = vault(env)
    write_record(env["records"], tool, path)
    app.add_vault(path)
    app.install("v", "obsidian-livesync", version=version,
                data={"syncIgnoreRegEx": current, "syncInternalFilesIgnorePatterns": "\\/node_modules\\/, \\/\\.git\\/, \\/obsidian-livesync\\/"})
    if enabled:
        app._set_enabled("v", "obsidian-livesync", True)
    os.makedirs(os.path.join(path, "src"), exist_ok=True)
    open(os.path.join(path, "src", "x.py"), "w").write("")
    return path


def test_left_out_list_is_written_through_livesync_and_read_back(tool, env, app, capsys):
    retired = MANIFEST["sync_filter"]["retired"][0]
    path = livesync_vault(tool, env, app, current=f"^planner/|[]|{retired}")
    code, out = run(tool, path, capsys)
    assert code == 0, out
    written = data_json(path, "obsidian-livesync")["syncIgnoreRegEx"].split("|[]|")
    assert "^planner/" in written and retired not in written
    assert any(re.search(e, "src/x.py") for e in written)
    fm, block, body = record_of(tool, env, path)
    assert fm["filter_kept"] == ["^planner/"]
    assert fm["filter_dropped"] == [retired]
    assert block["filter_written"] == written
    assert "  kept (" in out and "  added (" in out and "  dropped (1):" in out
    assert "dropped from the left-out list" in body
    app.calls.clear()
    code, out = run(tool, path, capsys)
    assert app.writes() == [] and "no change" in out


def test_an_unknown_livesync_version_stops_before_anything_is_written(tool, env, app, capsys):
    path = livesync_vault(tool, env, app, version="1.0.39")
    code, out = run(tool, path, capsys)
    assert code == 2 and "LiveSync 1.0.39 is a version setup has not driven" in out
    assert not any(c[0] == "livesync" for c in app.calls)
    fm, _block, _ = record_of(tool, env, path)
    assert fm["setup_state"].startswith("stopped at 3-left-out")


def test_livesync_switched_off_is_never_switched_on(tool, env, app, capsys):
    path = livesync_vault(tool, env, app, enabled=False)
    code, out = run(tool, path, capsys)
    assert code == 2 and "never switches it on" in out
    assert ("plugin:enable", "obsidian-livesync") not in app.calls


def test_without_livesync_the_lists_are_recorded_for_the_join(tool, env, app, capsys):
    path = vault(env)
    write_record(env["records"], tool, path)
    code, out = run(tool, path, capsys)
    assert code == 0
    _fm, block, _ = record_of(tool, env, path)
    assert block["filter_pending"]["left_out"]
    assert "the join writes them (stage 4)" in out


def test_undecided_paths_are_listed_on_the_record_with_size_and_rule(tool, env, app, capsys):
    path = vault(env)
    write_record(env["records"], tool, path)
    with open(os.path.join(path, "notes", "poster.png"), "wb") as f:
        f.truncate(6 * 1024 * 1024)
    run(tool, path, capsys)
    fm, _block, _ = record_of(tool, env, path)
    assert fm["filter_undecided"] == ["notes/poster.png | 6.0 MB | G: an image over 5 MB"]


# ---- the vault's own file through the verb

def test_filter_extra_moves_into_the_vault_file_once_uncommitted(tool, env, app, capsys):
    path = vault(env)
    git(path, "init", "-q")
    write_record(env["records"], tool, path, extra='["^backups/"]')
    code, out = run(tool, path, capsys)
    assert code == 0, out
    data = yaml.safe_load(open(os.path.join(path, ".vault-sync.yaml")))
    assert data == {"version": 1, "extra": ["^backups/"]}
    assert "?? .vault-sync.yaml" in git(path, "status", "--porcelain")   # left for the vault's own project
    fm, block, _ = record_of(tool, env, path)
    assert fm["filter_extra"] == [] and block["filter_extra_folded"]
    assert block["vault_file"]["content"].endswith("- ^backups/\n")
    code, out = run(tool, path, capsys)
    assert "moved the record's filter_extra" not in out


def test_a_malformed_vault_file_stops_the_vault_with_the_reason_on_the_record(tool, env, app, capsys):
    path = vault(env)
    write_record(env["records"], tool, path)
    open(os.path.join(path, ".vault-sync.yaml"), "w").write("version: 1\nextra: [\n")
    code, out = run(tool, path, capsys)
    assert code == 2 and "does not parse" in out
    assert app.writes() == []
    fm, _block, _ = record_of(tool, env, path)
    assert "does not parse" in fm["setup_state"]


def test_a_deleted_vault_file_is_noticed_and_kept_on_the_record(tool, env, app, capsys):
    path = vault(env)
    write_record(env["records"], tool, path)
    open(os.path.join(path, ".vault-sync.yaml"), "w").write("version: 1\nleave_out: [notes/a.md]\n")
    run(tool, path, capsys)
    os.unlink(os.path.join(path, ".vault-sync.yaml"))
    code, out = run(tool, path, capsys)
    assert ".vault-sync.yaml is missing; the record keeps its last-seen copy" in out
    _fm, block, _ = record_of(tool, env, path)
    assert "notes/a.md" in block["vault_file"]["content"]


# ---- stops

@pytest.mark.parametrize("policy", ["hold", "never", "obsidian-sync"])
def test_a_vault_whose_policy_says_no_is_not_touched(tool, env, app, capsys, policy):
    path = vault(env)
    write_record(env["records"], tool, path, policy=policy)
    code, out = run(tool, path, capsys)
    assert code == 2 and f"policy is {policy}" in out
    assert app.calls == []


def test_another_sync_engine_stops_the_run(tool, env, app, capsys):
    path = vault(env)
    write_record(env["records"], tool, path)
    app.add_vault(path)
    app._set_enabled("v", "remotely-save", True)
    app.calls.clear()
    code, out = run(tool, path, capsys)
    assert code == 2 and "another sync engine" in out and app.writes() == []


def test_a_closed_window_is_left_as_found_without_open(tool, env, app, capsys):
    path = vault(env)
    write_record(env["records"], tool, path)
    app.add_vault(path)
    app.open.discard(path)
    code, out = run(tool, path, capsys)
    assert code == 2 and "leaves windows as it finds them" in out


# ---- G4: no push in this version

def test_without_no_sync_it_stops_after_stage_3_saying_the_push_is_not_built(tool, env, app, capsys):
    path = vault(env)
    write_record(env["records"], tool, path)
    code, out = run(tool, path, capsys, no_sync=False)
    assert code == 2 and "the push to LiveSync is not built in this version" in out
    fm, block, _ = record_of(tool, env, path)
    assert block["stages"]["3-left-out"] == "done"
    assert block["stages"]["4-sync"].startswith("stopped")


def test_the_setup_code_holds_no_secret_read_and_no_livesync_push(tool):
    source = open(tool.__file__).read()
    start = source.index("# ------------------------------------------------------------------------------ setup (loop 1)")
    section = source[start:source.index("\ndef git_root(folder):")]
    code_lines = "\n".join(l for l in section.splitlines() if not l.lstrip().startswith("#"))
    for forbidden in ('"op"', "'op'", "op read", "op item", "security find", "find-generic-password", "Keychain(",
                      "replicate(", "rebuild(", "rebuildAll", "fetchAll", "configureHiddenFileSync", "openReplication",
                      "'FETCH'", '"FETCH"', "markRemoteResolved", "tryResetRemoteDatabase"):
        assert forbidden not in code_lines, forbidden


# ---- G5: standalone

def test_runs_to_the_end_with_no_watchbill_and_no_records_folder(tool, env, app, capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("OBSIDIAN_VAULT_SETUP_RECORDS", "none")
    assert shutil.which("watchbill") is None
    path = vault(env)
    code, out = tool.run_setup(path, args(path, profile=None)), capsys.readouterr().out
    assert code == 0, out
    assert "no record for this vault and no records folder" in out
    code, out = tool.run_setup(path, args(path, profile=None)), capsys.readouterr().out
    assert code == 0 and "no change" in out


# ---- one writer per vault

def _hold(lock_dir, home, ready, release):
    os.environ["VAULT_LIFECYCLE_LOCK_DIR"] = lock_dir
    tool = load_tool()
    with tool.VaultLock(home, "a test writer"):
        ready.set()
        release.wait(10)


def test_a_second_writer_on_the_vault_stops_with_who_holds_it(tool, env, app, capsys, monkeypatch):
    path = vault(env)
    write_record(env["records"], tool, path)
    monkeypatch.setenv("VAULT_LIFECYCLE_LOCK_WAIT", "0.3")
    ctx = multiprocessing.get_context("fork")
    ready, release = ctx.Event(), ctx.Event()
    p = ctx.Process(target=_hold, args=(os.environ["VAULT_LIFECYCLE_LOCK_DIR"], path, ready, release))
    p.start()
    try:
        assert ready.wait(10)
        with pytest.raises(tool.Stop) as caught:
            tool.run_setup(path, args(path))
        assert "a test writer" in str(caught.value)
    finally:
        release.set()
        p.join(10)


def test_the_lock_file_is_the_one_obsidian_vault_lifecycle_uses(tool, env):
    lock = tool.VaultLock("~/dev/docket", "x")
    assert lock.path == os.path.join(os.environ["VAULT_LIFECYCLE_LOCK_DIR"], "dev-docket.lock")
    assert tool.record_slug("~/AppData/ObsidianVaults/callimachus") == "appdata-obsidianvaults-callimachus"


def test_two_writers_on_one_record_keep_both_writes(tool, env, app, capsys):
    """Another writer (a verb, John's tick) changes the record while setup runs: setup carries over only its own
    fields, its block and its Log lines."""
    path = vault(env)
    rec = write_record(env["records"], tool, path)
    real = app.apply_settings

    def meanwhile(*a, **k):
        text = open(rec).read().replace('want_mel_present: "on"', 'want_mel_present: "off"')
        text = text.replace("- 2026-11-15 12:24 EST, a test: made", "- 2026-11-15 12:24 EST, a test: made\n- another writer's line")
        open(rec, "w").write(text)
        app.apply_settings = real
        return real(*a, **k)

    app.apply_settings = meanwhile
    tool.apply_settings = meanwhile
    code, out = run(tool, path, capsys)
    assert code == 0, out
    fm, block, body = record_of(tool, env, path)
    assert fm["want_mel_present"] == "off"
    assert "- another writer's line" in body
    assert block["last_written"]


def test_record_commit_with_plain_git_when_the_records_folder_is_a_repository(tool, env, app, capsys, monkeypatch):
    monkeypatch.delenv("VAULT_LIFECYCLE_NO_COMMIT")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    git(env["records"], "init", "-q")
    git(env["records"], "config", "user.email", "t@example.invalid")
    git(env["records"], "config", "user.name", "t")
    path = vault(env)
    rec = write_record(env["records"], tool, path)
    git(env["records"], "add", ".")
    git(env["records"], "commit", "-q", "-m", "start")
    code, out = run(tool, path, capsys)
    assert code == 0, out
    assert git(env["records"], "status", "--porcelain") == ""
    assert "obsidian-vault-setup setup: v changed" in git(env["records"], "log", "-1", "--format=%s")
    before = git(env["records"], "rev-parse", "HEAD")
    run(tool, path, capsys)
    assert git(env["records"], "rev-parse", "HEAD") == before   # a run that changed nothing commits nothing
    assert rec


def test_every_entry_is_a_valid_javascript_regular_expression(tool, env, app, capsys):
    node = shutil.which("node")
    if not node:
        pytest.skip("skipped: node is not installed, so the JavaScript check cannot run")
    path = livesync_vault(tool, env, app)
    os.makedirs(os.path.join(path, "odd (dir) [x]-y+z"), exist_ok=True)
    open(os.path.join(path, ".gitignore"), "w").write("odd (dir) [x]-y+z/\n")
    run(tool, path, capsys)
    entries = data_json(path, "obsidian-livesync")["syncIgnoreRegEx"].split("|[]|")
    script = "const e=JSON.parse(process.argv[1]); for (const p of e) { new RegExp(p); new RegExp(p, 'u'); } console.log('ok')"
    out = subprocess.run([node, "-e", script, json.dumps(entries)], capture_output=True, text=True)
    assert out.stdout.strip() == "ok", out.stderr


def test_the_finder_button_and_its_link_run_setup_no_sync():
    from setup_harness import ROOT
    script = (ROOT / "finder" / "open-in-obsidian.applescript").read_text()
    assert "obsidian-vault-setup setup --no-sync --git-root --open --launch --notify" in script
    assert "obsidian-vault-setup open " not in script


# ---- round 2 (verifier's round 1 and the lead designer's decisions of 2026-12-10)

def test_one_way_on_a_vault_without_livesync_the_pending_list_never_shrinks(tool, env, app, capsys):
    """Verifier, round 1, failure 2: a recorded entry is never dropped, and the first write after LiveSync
    arrives carries it."""
    path = vault(env)
    write_record(env["records"], tool, path)
    for i in range(12):
        with open(os.path.join(path, "notes", f"e{i}.txt"), "wb") as f:
            f.truncate(10 * 1024 * 1024)
    run(tool, path, capsys)
    _fm, block, _ = record_of(tool, env, path)
    entry = tool.path_entry("notes", True)
    assert entry in block["filter_pending"]["left_out"]
    for i in range(6):
        os.unlink(os.path.join(path, "notes", f"e{i}.txt"))
    run(tool, path, capsys)
    _fm, block, _ = record_of(tool, env, path)
    assert entry in block["filter_pending"]["left_out"]
    app.install("v", "obsidian-livesync", version="1.0.50", data={"syncIgnoreRegEx": ""})
    app._set_enabled("v", "obsidian-livesync", True)
    code, out = run(tool, path, capsys)
    assert code == 0, out
    assert entry in data_json(path, "obsidian-livesync")["syncIgnoreRegEx"].split("|[]|")


def test_an_entry_added_to_livesyncs_list_by_hand_is_kept_on_every_run(tool, env, app, capsys):
    """The lead designer's decision 4: an entry the tool did not write is kept and recorded, never removed."""
    path = livesync_vault(tool, env, app)
    run(tool, path, capsys)
    ls = data_json(path, "obsidian-livesync")
    ls["syncIgnoreRegEx"] += "|[]|^handadded/"
    write_json(os.path.join(path, ".obsidian/plugins/obsidian-livesync/data.json"), ls)
    code, out = run(tool, path, capsys)
    assert "^handadded/" in data_json(path, "obsidian-livesync")["syncIgnoreRegEx"].split("|[]|")
    fm, _block, body = record_of(tool, env, path)
    assert "^handadded/" in fm["filter_kept"]
    assert body.count('kept from the plugin\'s list (not written by setup): ["^handadded/"]') == 1
    app.calls.clear()
    code, out = run(tool, path, capsys)
    assert app.writes() == [] and "no change" in out


def test_an_entry_removed_from_livesyncs_list_by_hand_is_written_back(tool, env, app, capsys):
    """The list is the tool's own: a person changes it through the vault's file, never in LiveSync's setting. The
    entry here is one the rules do not compute (kept from the plugin's first list), so only the record's memory of
    what was written can bring it back."""
    path = livesync_vault(tool, env, app, current="^planner/")
    run(tool, path, capsys)
    ls = data_json(path, "obsidian-livesync")
    ls["syncIgnoreRegEx"] = "|[]|".join(e for e in ls["syncIgnoreRegEx"].split("|[]|") if e != "^planner/")
    write_json(os.path.join(path, ".obsidian/plugins/obsidian-livesync/data.json"), ls)
    run(tool, path, capsys)
    assert "^planner/" in data_json(path, "obsidian-livesync")["syncIgnoreRegEx"].split("|[]|")


def test_git_failing_in_a_repository_stops_before_any_list_is_written(tool, env, app, capsys, monkeypatch):
    path = livesync_vault(tool, env, app)
    git(path, "init", "-q")
    monkeypatch.setenv("PATH", str(env["tmp"] / "no-git-here"))
    code, out = run(tool, path, capsys)
    assert code == 2 and "rule B cannot be computed" in out
    assert not any(c[0] == "livesync" for c in app.calls)
    fm, _block, _ = record_of(tool, env, path)
    assert fm["setup_state"].startswith("stopped at 3-left-out: rule B cannot be computed")


def test_a_plugin_switched_off_by_hand_after_the_tool_switched_it_on_stays_off(tool, env, app, capsys):
    """The lead designer's decision 6: switching a plugin on is a managed setting too."""
    path = vault(env)
    write_record(env["records"], tool, path)
    run(tool, path, capsys)
    assert "window-title" in app.enabled_plugins("v")
    app._set_enabled("v", "window-title", False)   # a person switches it off
    app.calls.clear()
    code, out = run(tool, path, capsys)
    assert "window-title" not in app.enabled_plugins("v")
    assert ("plugin:enable", "window-title") not in app.calls
    assert "kept: set by hand: enabled:window-title = false" in out
    code, out = run(tool, path, capsys)
    _fm, _block, body = record_of(tool, env, path)
    assert body.count("kept: set by hand: enabled:window-title") == 1
    assert "kept: set by hand" not in out


def test_an_old_vault_with_a_profile_plugin_installed_and_off_keeps_it_off(tool, env, app, capsys):
    """Round 3 (the lead designer's decision): with no memory, an existing state counts as set by hand (D2 section 2,
    "A first run on an old vault ... every existing value counts as set by hand and is kept")."""
    path = vault(env)
    write_record(env["records"], tool, path)
    app.add_vault(path)
    app.install("v", "window-title", data={"template": "{{vault}} · {{note}}"})
    code, out = run(tool, path, capsys)
    assert "window-title" not in app.enabled_plugins("v")
    assert "kept: set by hand: enabled:window-title = false" in out
    assert ("install", "track-changes") in app.calls          # the roster plugin the run installs (off: not in the profile)
    code, out = run(tool, path, capsys, adopt_defaults=True)
    assert "window-title" in app.enabled_plugins("v")        # --adopt-defaults switches it on deliberately


def test_with_no_records_folder_a_plugin_switched_off_stays_off(tool, env, app, capsys, monkeypatch):
    monkeypatch.setenv("OBSIDIAN_VAULT_SETUP_RECORDS", "none")
    path = vault(env)
    run(tool, path, capsys)                       # a fresh folder: the run installs and switches on
    assert "window-title" in app.enabled_plugins("v")
    app._set_enabled("v", "window-title", False)  # a person switches it off
    app.calls.clear()
    code, out = run(tool, path, capsys)
    assert "window-title" not in app.enabled_plugins("v")
    assert ("plugin:enable", "window-title") not in app.calls
    assert "kept: set by hand: enabled:window-title = false" in out


def test_a_run_cut_off_while_a_plugin_is_on_only_for_its_settings_switches_it_back_off(tool, env, app, capsys):
    """Round 3: the temporary switch-on is announced, and the next run undoes it before anything else."""
    path = vault(env)
    write_record(env["records"], tool, path)
    run(tool, path, capsys)
    app._set_enabled("v", "track-changes", False)            # switched off by hand
    with open(tool.MANIFEST) as f:
        manifest = yaml.safe_load(f)
    manifest["plugins"]["track-changes"]["settings"]["localAuthorName"] = "J. Randall"   # a new default to save
    with open(tool.MANIFEST, "w") as f:
        yaml.safe_dump(manifest, f, allow_unicode=True)
    app.fail["apply_settings"] = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        tool.run_setup(path, args(path))
    assert "track-changes" in app.enabled_plugins("v")      # cut off while on for the save
    _fm, block, _ = record_of(tool, env, path)
    assert block["pending"].get("temporarily_on:track-changes") is True
    code, out = run(tool, path, capsys)
    assert "track-changes" not in app.enabled_plugins("v")
    assert "switched track-changes back off" in out
    _fm, block, _ = record_of(tool, env, path)
    assert "temporarily_on:track-changes" not in block["pending"]


def test_the_intent_of_a_settings_write_is_on_the_record_before_the_write(tool, env, app, capsys):
    """A plugin already on: only the settings write is announced (no switch-on to carry the intent with it)."""
    path = vault(env)
    write_record(env["records"], tool, path)
    app.add_vault(path)
    app.install("v", "window-title")
    app._set_enabled("v", "window-title", True)
    app.fail["apply_settings"] = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        tool.run_setup(path, args(path))
    _fm, block, _ = record_of(tool, env, path)
    assert block["pending"] == {"plugin:window-title:template": "{{vault}} · {{note}}"}


def test_nothing_of_the_tools_state_is_written_under_dot_obsidian(tool, env, app, capsys):
    path = livesync_vault(tool, env, app)
    tc = os.path.join(path, ".obsidian/plugins/track-changes/data.json")
    run(tool, path, capsys)
    write_json(tc, dict(read_json(tc, {}), localAuthorName="Somebody Else"))
    run(tool, path, capsys)
    for dirpath, _dirs, files in os.walk(os.path.join(path, ".obsidian")):
        for name in files:
            text = open(os.path.join(dirpath, name), errors="replace").read()
            for word in ("last_written", "kept_by_hand", "filter_written", "Setup state", "pending"):
                assert word not in text, (name, word)
    _fm, block, _ = record_of(tool, env, path)
    assert block["last_written"] and block["kept_by_hand"]


def test_the_setup_tools_record_commit_is_tried_once_more_when_it_meets_another(tool, env, monkeypatch):
    path = vault(env)
    rec_path = write_record(env["records"], tool, path)
    monkeypatch.delenv("VAULT_LIFECYCLE_NO_COMMIT")
    rec = tool.VaultRecord(env["records"], path)
    rec.log("a change")
    rec.save()
    calls = []

    def fake(argv, *a, **k):
        if "commit" in argv:
            calls.append(argv)
            if len(calls) == 1:
                return subprocess.CompletedProcess(argv, 128, "", "fatal: Unable to create '.git/index.lock': File exists.")
        if "rev-parse" in argv:
            return subprocess.CompletedProcess(argv, 0, "true\n", "")
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(tool.subprocess, "run", fake)
    assert rec.commit("m") is None
    assert len(calls) == 2
    assert rec_path


@pytest.mark.parametrize("breakage", ["config", "head"])
def test_a_broken_repository_stops_the_run_with_no_list_written(tool, env, app, capsys, breakage):
    """The verifier's round-2 failure, end to end: a repository ignoring secret-notes.md, git broken, exit 2."""
    path = livesync_vault(tool, env, app)
    git(path, "init", "-q")
    open(os.path.join(path, ".gitignore"), "w").write("secret-notes.md\n")
    open(os.path.join(path, "secret-notes.md"), "w").write("s")
    if breakage == "config":
        open(os.path.join(path, ".git", "config"), "w").write("[core\n bad = \n")
    else:
        open(os.path.join(path, ".git", "HEAD"), "w").write("garbage\n")
    code, out = run(tool, path, capsys)
    assert code == 2 and "rule B cannot be computed" in out
    assert not any(c[0] == "livesync" for c in app.calls)
    assert data_json(path, "obsidian-livesync")["syncIgnoreRegEx"] == ""
    fm, _block, _ = record_of(tool, env, path)
    assert fm["setup_state"].startswith("stopped at 3-left-out: rule B cannot be computed")


# ---- round 6: rule B's entries are unconditional, and the finished list is checked by JavaScript

def js_misses(joined, paths, tool=None):
    """The paths the list does not keep out, as LiveSync reads it, judged both on the disk name and on the name Obsidian
    hands LiveSync (normalizePath): the functions cut from the bundles on this Mac when there are some, else the tool's
    models of them (rounds 7 and 8)."""
    from setup_harness import (bundle_functions, judge_in_both_forms, livesync_bundle, obsidian_bundle,
                               obsidian_normalize_function)
    if not shutil.which("node"):
        pytest.skip("skipped: node is not installed, so LiveSync's matching cannot be run")
    tool = tool or load_tool()
    bundle = livesync_bundle()
    livesync = bundle_functions(bundle) if bundle else tool.LIVESYNC_MODEL_JS
    app = obsidian_bundle()
    normalize = (obsidian_normalize_function(app) if app else None) or tool.OBSIDIAN_NORMALIZE_JS
    [answer] = judge_in_both_forms(livesync, normalize, [[joined, "i", paths]])
    assert answer != "error", f"LiveSync could not parse {joined!r}"
    return [p for p, kept_out in zip(paths, answer) if not kept_out]


def repo_livesync_vault(tool, env, app):
    path = livesync_vault(tool, env, app)
    git(path, "init", "-q")
    return path


def test_round6_case_1_an_extra_pattern_that_matches_the_folder_but_no_file(tool, env, app, capsys):
    """The verifier's case 1: .gitignore has private/, the vault's file has extra (^|/)private/$. Python matched
    "private/" and skipped rule B; LiveSync tests file paths and never matches."""
    path = repo_livesync_vault(tool, env, app)
    open(os.path.join(path, ".gitignore"), "w").write("private/\n")
    open(os.path.join(path, ".vault-sync.yaml"), "w").write("version: 1\nextra: ['(^|/)private/$']\n")
    os.makedirs(os.path.join(path, "private"))
    open(os.path.join(path, "private", "secret.md"), "w").write("s")
    code, out = run(tool, path, capsys)
    assert code == 0, out
    joined = data_json(path, "obsidian-livesync")["syncIgnoreRegEx"]
    assert js_misses(joined, ["private/secret.md"]) == []


def test_round6_case_2_a_name_ending_in_a_line_feed(tool, env, app, capsys):
    """The verifier's case 2: `*.log?` ignored and a file named dump.log<LF>. Python's `$` matched before the final
    line feed, so rule D's pattern seemed to cover it; JavaScript's `$` does not."""
    path = repo_livesync_vault(tool, env, app)
    open(os.path.join(path, ".gitignore"), "w").write("*.log?\n")
    open(os.path.join(path, "dump.log\n"), "w").write("s")
    code, out = run(tool, path, capsys)
    assert code == 0, out
    joined = data_json(path, "obsidian-livesync")["syncIgnoreRegEx"]
    assert js_misses(joined, ["dump.log\n"]) == []


def test_round6_a_pattern_the_two_engines_read_differently(tool, env, app, capsys):
    r"""`\A` is the start of the text to Python and a literal A to JavaScript: an extra `\Aprivate/` made Python prune
    the folder while LiveSync never matches it."""
    path = repo_livesync_vault(tool, env, app)
    open(os.path.join(path, ".gitignore"), "w").write("private/\n")
    open(os.path.join(path, ".vault-sync.yaml"), "w").write("version: 1\nextra: ['\\Aprivate/']\n")
    os.makedirs(os.path.join(path, "private"))
    open(os.path.join(path, "private", "secret.md"), "w").write("s")
    code, out = run(tool, path, capsys)
    assert code == 0, out
    assert js_misses(data_json(path, "obsidian-livesync")["syncIgnoreRegEx"], ["private/secret.md"]) == []


def test_round6_the_final_check_stops_a_list_that_misses_a_path(tool, env, app, capsys, monkeypatch):
    """Rule B made to skip a path on purpose: the final check finds it and nothing is written."""
    path = repo_livesync_vault(tool, env, app)
    open(os.path.join(path, ".gitignore"), "w").write("secret.md\n")
    open(os.path.join(path, "secret.md"), "w").write("s")
    real = tool.compute_left_out

    def skipping(*a, **k):
        result = real(*a, **k)
        result["entries"] = [e for e in result["entries"] if "secret" not in e]
        return result

    monkeypatch.setattr(tool, "compute_left_out", skipping)
    code, out = run(tool, path, capsys)
    assert code == 2 and "would not keep out 1 path(s)" in out and '"secret.md"' in out
    assert not any(c[0] == "livesync" for c in app.calls)
    fm, block, _ = record_of(tool, env, path)
    assert "secret.md" in fm["setup_state"] and "filter_written" not in block


def test_round6_no_node_stops_and_never_falls_back_to_python(tool, env, app, capsys, monkeypatch):
    path = repo_livesync_vault(tool, env, app)
    open(os.path.join(path, ".gitignore"), "w").write("secret.md\n")
    open(os.path.join(path, "secret.md"), "w").write("s")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert shutil.which("node") is None
    code, out = run(tool, path, capsys)
    assert code == 2 and "node is not installed" in out
    assert not any(c[0] == "livesync" for c in app.calls)


def test_round6_the_check_reads_patterns_with_flag_i_and_whole_file_paths(tool):
    if not shutil.which("node"):
        pytest.skip("skipped: node is not installed")
    assert tool.livesync_gaps("^Private\\/", ["private/x.md"]) == []
    assert tool.livesync_gaps("^private\\/$", ["private/x.md"]) == ["private/x.md"]


def test_round6_pythons_own_matches_read_dollar_as_the_very_end(tool):
    assert tool.python_pattern(r"\.log$").search("dump.log\n") is None
    assert tool.python_pattern(r"\.log$").search("dump.LOG")
    assert tool.python_pattern(r"[$]x").search("$x")            # a $ inside a class is a character


def test_round6_a_pattern_on_a_folder_alone_does_not_hide_it_from_the_other_rules(tool, env):
    """extra `^exports/$` matches the folder but no file in it, so the folder is still judged by rule G."""
    path = vault(env)
    for i in range(12):
        with open(os.path.join(path, "notes", f"e{i}.txt"), "wb") as f:
            f.truncate(10 * 1024 * 1024)
    choices = {"extra": ["^notes/$"], "code": None, "include": [], "leave_out": []}
    r = tool.compute_left_out(path, MANIFEST["sync_filter"], choices)
    assert any(u["path"] == "notes/" for u in r["undecided"])


# ---- round 7: what LiveSync strips, inversion, and node's answers

@pytest.mark.parametrize("name, ignore", [
    ("my secret.md", "my secret.md"),
    ("Private Journal/2026.md", "Private Journal/"),
    ("client files/ssn.md", "client files/"),
    ("dump.log\n", "*.log?"),
    ("a\tb.md", "a?b.md"),
])
def test_round7_a_git_ignored_name_with_what_livesync_strips_is_kept_out(tool, env, app, capsys, name, ignore):
    path = repo_livesync_vault(tool, env, app)
    open(os.path.join(path, ".gitignore"), "w").write(ignore.replace(" ", "\\ ") + "\n" if ignore.endswith(" ") else ignore + "\n")
    full = os.path.join(path, name)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    open(full, "w").write("s")
    code, out = run(tool, path, capsys)
    assert code == 0, out
    joined = data_json(path, "obsidian-livesync")["syncIgnoreRegEx"]
    assert " " not in joined and "\n" not in joined and "\t" not in joined and "\r" not in joined
    assert js_misses(joined, [name], tool) == []
    assert js_misses(joined, ["notes/a.md"], tool) == ["notes/a.md"]     # ordinary notes still sync


def test_round7_a_leave_out_path_with_a_space_is_kept_out(tool, env, app, capsys):
    path = repo_livesync_vault(tool, env, app)
    open(os.path.join(path, ".vault-sync.yaml"), "w").write("version: 1\nleave_out: ['Tax Papers']\n")
    os.makedirs(os.path.join(path, "Tax Papers"))
    open(os.path.join(path, "Tax Papers", "2025.md"), "w").write("s")
    code, out = run(tool, path, capsys)
    assert code == 0, out
    assert js_misses(data_json(path, "obsidian-livesync")["syncIgnoreRegEx"], ["Tax Papers/2025.md"], tool) == []


def test_round7_an_extra_pattern_holding_a_space_is_written_encoded(tool, env, app, capsys):
    path = repo_livesync_vault(tool, env, app)
    open(os.path.join(path, ".vault-sync.yaml"), "w").write("version: 1\nextra: ['^Old Notes/']\n")
    os.makedirs(os.path.join(path, "Old Notes"))
    open(os.path.join(path, "Old Notes", "a.md"), "w").write("s")
    code, out = run(tool, path, capsys)
    assert code == 0, out
    joined = data_json(path, "obsidian-livesync")["syncIgnoreRegEx"]
    assert "^Old\\x20Notes/" in joined.split("|[]|")
    assert js_misses(joined, ["Old Notes/a.md"], tool) == []


def test_round7_a_kept_entry_livesync_reads_stripped_is_reported_not_rewritten(tool, env, app, capsys):
    path = livesync_vault(tool, env, app, current="^Old Notes/")
    code, out = run(tool, path, capsys)
    assert code == 0, out
    assert "^Old Notes/" in data_json(path, "obsidian-livesync")["syncIgnoreRegEx"].split("|[]|")   # not rewritten
    assert 'kept: LiveSync reads this without its spaces: "^Old Notes/"' in out
    fm, _block, body = record_of(tool, env, path)
    assert fm["filter_kept_stripped"] == ["^Old Notes/"]
    run(tool, path, capsys)
    _fm, _block, body = record_of(tool, env, path)
    assert body.count("kept: LiveSync reads this without its spaces") == 1


def test_round7_an_inverting_entry_in_the_plugins_list_stops(tool, env, app, capsys):
    path = livesync_vault(tool, env, app, current="!!^notes/")
    code, out = run(tool, path, capsys)
    assert code == 2 and "inverted pattern" in out
    assert not any(c[0] == "livesync" for c in app.calls)


def test_round7_an_inverting_entry_hidden_by_a_space_stops(tool, env, app, capsys):
    path = livesync_vault(tool, env, app, current="! !^notes/")      # LiveSync strips the space: !!^notes/
    code, out = run(tool, path, capsys)
    assert code == 2 and "inverted pattern" in out


def test_round7_an_inverting_extra_in_the_vault_file_stops(tool, env, app, capsys):
    path = repo_livesync_vault(tool, env, app)
    open(os.path.join(path, ".vault-sync.yaml"), "w").write("version: 1\nextra: ['!!^notes/']\n")
    code, out = run(tool, path, capsys)
    assert code == 2 and "inverted pattern" in out


def test_round7_a_leading_bang_in_an_extra_is_escaped(tool):
    assert tool.encode_pattern("!x") == "\\!x"
    assert tool.encode_pattern("^a\\ b") == "^a\\x20b"          # an escaped space too


@pytest.mark.parametrize("returncode, stdout", [(1, "{}"), (0, "[]"), (0, ""), (0, '{"missed": "x"}'), (1, '{"missed": []}')])
def test_round7_node_answers_that_are_not_a_clean_result_stop(tool, monkeypatch, returncode, stdout):
    monkeypatch.setattr(tool.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a[0], returncode, stdout, ""))
    with pytest.raises(tool.Stop):
        tool.livesync_gaps("^a", ["a"])


def test_round7_the_model_answers_as_livesyncs_own_functions_do(tool):
    """The tool's model of LiveSync's parsing against the functions cut from the real bundle, on the same lists,
    flags and paths: identical answers required."""
    from setup_harness import bundle_functions, livesync_bundle, run_livesync_parse
    bundle = livesync_bundle()
    if not bundle:
        pytest.skip("skipped: no LiveSync bundle on this Mac (no vault in Obsidian's list has the plugin)")
    if not shutil.which("node"):
        pytest.skip("skipped: node is not installed")
    paths = ["my secret.md", "mysecret.md", "Private Journal/2026.md", "PRIVATE JOURNAL/x.md", "dump.log\n", "dump.log",
             "a\tb.md", "notes/a.md", "src/x.py", ".obsidian/plugins/x/data.json", "Tax Papers/2025.md", "!!x"]
    lists = ["^my\\x20secret\\.md$", "^my secret\\.md$", "^Private\\x20Journal\\/|[]|(^|/)src/", "^dump\\.log\\n$",
             "^dump\\.log\n$", "^a\\tb\\.md$", "!!^notes/", "! !^notes/", "|[]||[]|^Tax\\x20Papers/|[]|", "(", "",
             "^\\!!x$", "\\.obsidian\\/", "^private\\x20journal\\/"]
    cases = [[l, flags, paths] for l in lists for flags in ("i", "")]
    model = run_livesync_parse(tool.LIVESYNC_MODEL_JS, cases)
    real = run_livesync_parse(bundle_functions(bundle), cases)
    assert model == real


def test_round7_the_check_follows_the_vaults_case_setting(tool):
    if not shutil.which("node"):
        pytest.skip("skipped: node is not installed")
    assert tool.livesync_gaps("^A\\.md$", ["a.md"]) == []                          # LiveSync's default: flag i
    assert tool.livesync_gaps("^A\\.md$", ["a.md"], case_sensitive=True) == ["a.md"]  # handleFilenameCaseSensitive on


def test_round7_a_default_pattern_holding_a_space_is_written_encoded(tool, tmp_path):
    rules = json.loads(json.dumps(MANIFEST["sync_filter"]))
    rules["default"]["drafts"] = ["^Old Drafts/"]
    rules["by_type"] = rules["by_type"] + ["\\.tmp file$"]
    r = tool.compute_left_out(str(tmp_path), rules)
    assert "^Old\\x20Drafts/" in r["entries"] and "\\.tmp\\x20file$" in r["entries"]
    assert all(" " not in e for e in r["entries"])


# ---- round 8: names Obsidian rewrites, widened entries and their neighbours

ODD_NAMES = [
    ("bank\u00a0statement.md", "bank*statement.md"),
    ("Private\u00a0Journal/2026.md", "Private*Journal/"),
    ("client\u202ffiles/ssn.md", "client*files/"),
    ("a\\b secret.md", "a?b secret.md"),
    ("\U0001F512 secret.md", "*secret.md"),
    ("se\u200bcret.md", "se*cret.md"),
    ("\u0424\u043e\u0442\u043e/\u0441\u043d\u0438\u043c\u043e\u043a.md", "\u0424\u043e\u0442\u043e/"),
]


@pytest.mark.parametrize("name, ignore", ODD_NAMES)
def test_round8_a_name_obsidian_rewrites_is_kept_out_in_both_forms(tool, env, app, capsys, name, ignore):
    path = repo_livesync_vault(tool, env, app)
    open(os.path.join(path, ".gitignore"), "w").write(ignore + "\n")
    full = os.path.join(path, name)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    open(full, "w").write("s")
    code, out = run(tool, path, capsys)
    assert code == 0, out
    joined = data_json(path, "obsidian-livesync")["syncIgnoreRegEx"]
    assert js_misses(joined, [name], tool) == []
    assert js_misses(joined, ["notes/a.md"], tool) == ["notes/a.md"]


def test_round8_ordinary_notes_beside_an_odd_named_ignored_file_still_sync(tool, env, app, capsys):
    path = repo_livesync_vault(tool, env, app)
    open(os.path.join(path, ".gitignore"), "w").write("notes/*secret*\n")
    open(os.path.join(path, "notes", "tax\u00a0secret.md"), "w").write("s")
    for n in ("plan.md", "budget.md", "tax-notes.md"):
        open(os.path.join(path, "notes", n), "w").write("n")
    code, out = run(tool, path, capsys)
    assert code == 0, out
    joined = data_json(path, "obsidian-livesync")["syncIgnoreRegEx"]
    assert js_misses(joined, ["notes/tax\u00a0secret.md"], tool) == []
    assert js_misses(joined, ["notes/plan.md", "notes/budget.md", "notes/tax-notes.md"], tool) == \
        ["notes/plan.md", "notes/budget.md", "notes/tax-notes.md"]


def test_round8_the_check_judges_obsidians_form_of_a_path(tool):
    """An entry that matches the disk name but not Obsidian's form is a miss: the check stops."""
    if not shutil.which("node"):
        pytest.skip("skipped: node is not installed")
    disk = "bank\u00a0statement.md"
    missed = tool.livesync_gaps("^bank\u00a0statement\\.md$", [disk])
    assert missed and "as Obsidian names it: bank statement.md" in missed[0]
    joined = "|[]|".join(tool.path_entry(f, False) for f in tool.entry_forms(disk))
    assert tool.livesync_gaps(joined, [disk]) == []


def test_round8_the_normalize_model_answers_as_obsidians_own_function_does(tool):
    from setup_harness import obsidian_bundle, obsidian_normalize_function
    app = obsidian_bundle()
    real = obsidian_normalize_function(app) if app else None
    if not real:
        pytest.skip("skipped: no Obsidian app bundle with a recognisable normalizePath on this Mac")
    if not shutil.which("node"):
        pytest.skip("skipped: node is not installed")
    paths = ["bank\u00a0statement.md", "a\\b secret.md", "//x//y/", "\\x\\", "cafe\u0301.md", "c\u202ff/s.md",
             "\U0001F512 x.md", "se\u200bcret.md", "  spaced  .md", "", "/", "a/./b"]
    script = "const paths=JSON.parse(require('fs').readFileSync(0,'utf8'));process.stdout.write(JSON.stringify(paths.map(obsidianNormalizePath)))"
    def run_js(prelude):
        out = subprocess.run([shutil.which("node"), "-e", prelude + script], input=json.dumps(paths), capture_output=True, text=True)
        assert out.returncode == 0, out.stderr
        return json.loads(out.stdout)
    assert run_js(tool.OBSIDIAN_NORMALIZE_JS) == run_js(real)


# ---- round 9: exact entries, and neighbours reported from the finished list on every run

def plain_vault(tool, env, app):
    """A vault without git, with LiveSync, and ordinary notes in several folders."""
    path = livesync_vault(tool, env, app)
    for rel in ("notes/b.md", "projects/plan.md", "board.base", "map.canvas"):
        os.makedirs(os.path.dirname(os.path.join(path, rel)) or path, exist_ok=True)
        open(os.path.join(path, rel), "w").write("n")
    return path


ORDINARY = ["notes/a.md", "notes/b.md", "projects/plan.md", "board.base", "map.canvas"]


@pytest.mark.parametrize("folder", ["\u0424\u043e\u0442\u043e", "\U0001F4F7", "\u79c1"])
def test_round9_a_left_out_folder_named_in_other_letters_catches_only_itself(tool, env, app, capsys, folder):
    """Round 8's failure 1: Фото/, 📷/ and leave_out ['私'] became ^[^/]+\\/ and left every foldered note out."""
    path = plain_vault(tool, env, app)
    open(os.path.join(path, ".vault-sync.yaml"), "w").write(f"version: 1\nleave_out: [{json.dumps(folder, ensure_ascii=False)}]\n")
    os.makedirs(os.path.join(path, folder))
    open(os.path.join(path, folder, "x.md"), "w").write("s")
    code, out = run(tool, path, capsys)
    assert code == 0, out
    joined = data_json(path, "obsidian-livesync")["syncIgnoreRegEx"]
    assert js_misses(joined, [f"{folder}/x.md"], tool) == []
    assert js_misses(joined, ORDINARY, tool) == ORDINARY
    fm, _block, _ = record_of(tool, env, path)
    assert not fm.get("filter_also_left_out")


@pytest.mark.parametrize("folder", ["\u0424\u043e\u0442\u043e", "\U0001F4F7"])
def test_round9_an_ignored_folder_named_in_other_letters_catches_only_itself(tool, env, app, capsys, folder):
    path = repo_livesync_vault(tool, env, app)
    open(os.path.join(path, ".gitignore"), "w").write(folder + "/\n")
    os.makedirs(os.path.join(path, folder))
    open(os.path.join(path, folder, "x.md"), "w").write("s")
    open(os.path.join(path, "notes", "b.md"), "w").write("n")
    git(path, "add", "notes")
    code, out = run(tool, path, capsys)
    assert code == 0, out
    joined = data_json(path, "obsidian-livesync")["syncIgnoreRegEx"]
    assert js_misses(joined, [f"{folder}/x.md"], tool) == []
    assert js_misses(joined, ["notes/a.md", "notes/b.md"], tool) == ["notes/a.md", "notes/b.md"]
    fm, _block, _ = record_of(tool, env, path)
    assert not fm.get("filter_also_left_out")


def test_round9_a_hyphen_name_is_not_caught_by_the_entry_for_a_no_break_space(tool, env, app, capsys):
    path = repo_livesync_vault(tool, env, app)
    open(os.path.join(path, ".gitignore"), "w").write("a\u00a0b.md\n")
    open(os.path.join(path, "a\u00a0b.md"), "w").write("s")
    open(os.path.join(path, "a-b.md"), "w").write("n")
    git(path, "add", "a-b.md")
    code, out = run(tool, path, capsys)
    assert code == 0, out
    joined = data_json(path, "obsidian-livesync")["syncIgnoreRegEx"]
    assert js_misses(joined, ["a\u00a0b.md"], tool) == []
    assert js_misses(joined, ["a-b.md"], tool) == ["a-b.md"]
    fm, _block, _ = record_of(tool, env, path)
    assert not fm.get("filter_also_left_out")


def test_round9_the_one_true_collision_is_reported(tool, env, app, capsys):
    """A tracked `bank statement.md` beside an ignored `bank<U+00A0>statement.md`: Obsidian names both the same, so
    the entry that keeps the ignored one out also catches the tracked one. Reported on the record and printed."""
    path = repo_livesync_vault(tool, env, app)
    open(os.path.join(path, ".gitignore"), "w").write("bank\u00a0statement.md\n")
    open(os.path.join(path, "bank\u00a0statement.md"), "w").write("s")
    open(os.path.join(path, "bank statement.md"), "w").write("n")
    git(path, "add", "bank statement.md")
    code, out = run(tool, path, capsys)
    assert code == 0, out
    assert "also left out, though no rule meant it: bank statement.md | ^bank\\x20statement\\.md$" in out
    fm, _block, _ = record_of(tool, env, path)
    assert fm["filter_also_left_out"] == ["bank statement.md | ^bank\\x20statement\\.md$"]


def test_round9_a_kept_entry_that_catches_a_tracked_note_is_reported_on_every_run(tool, env, app, capsys):
    """Round 8's failure 2: the report was emptied on the next run while the entry still caught the note."""
    path = livesync_vault(tool, env, app, current="^notes\\/a")
    git(path, "init", "-q")
    git(path, "add", "notes")
    for _ in range(2):
        code, out = run(tool, path, capsys)
        assert code == 0, out
        fm, _block, _ = record_of(tool, env, path)
        assert fm["filter_also_left_out"] == ["notes/a.md | ^notes\\/a"]
        assert "also left out, though no rule meant it: notes/a.md | ^notes\\/a" in out


def test_round9_in_a_vault_without_git_ordinary_notes_are_the_neighbours(tool, env, app, capsys):
    path = plain_vault(tool, env, app)
    ls = data_json(path, "obsidian-livesync")
    ls["syncIgnoreRegEx"] = "^projects\\/"
    write_json(os.path.join(path, ".obsidian/plugins/obsidian-livesync/data.json"), ls)
    code, out = run(tool, path, capsys)
    assert code == 0, out
    fm, _block, _ = record_of(tool, env, path)
    assert fm["filter_also_left_out"] == ["projects/plan.md | ^projects\\/"]


def test_round9_entries_are_exact_for_every_form(tool):
    entries = [tool.path_entry(f, False) for f in tool.entry_forms("bank\u00a0statement.md")]
    assert "^bank\u00a0statement\\.md$" in entries and "^bank\\x20statement\\.md$" in entries
    assert all("[^/]" not in e and ".*" not in e for e in entries)
    assert tool.path_entry("a\\b secret.md", False) == "^a\\\\b\\x20secret\\.md$"
    assert tool.path_entry(tool.obsidian_name("a\\b secret.md"), False) == "^a\\/b\\x20secret\\.md$"


def test_round9_the_python_form_of_obsidians_name_matches_the_model(tool):
    if not shutil.which("node"):
        pytest.skip("skipped: node is not installed")
    paths = ["bank\u00a0statement.md", "a\\b secret.md", "//x//y/", "\\x\\", "cafe\u0301.md", "c\u202ff/s.md",
             "\U0001F512 x.md", "se\u200bcret.md", "  spaced  .md", "", "/", "a/./b", "\u0424\u043e\u0442\u043e/x.md"]
    script = "const paths=JSON.parse(require('fs').readFileSync(0,'utf8'));process.stdout.write(JSON.stringify(paths.map(obsidianNormalizePath)))"
    out = subprocess.run([shutil.which("node"), "-e", tool.OBSIDIAN_NORMALIZE_JS + script], input=json.dumps(paths),
                         capture_output=True, text=True)
    assert json.loads(out.stdout) == [tool.obsidian_name(p) for p in paths]


# ---- round 10: includes of rewritten names, the report without node, filter_extra after the fold

def confirm_include(tool, env, home, rel):
    """John's confirmed decision on the record (the later `omit` verb writes it), and the include in the vault's file."""
    rec = os.path.join(env["records"], tool.record_slug(home) + ".md")
    fm, body = tool.parse_record(open(rec).read())
    block = tool.read_setup_block(body)
    block.setdefault("filter_confirmed", []).append({"path": rel, "decision": "include", "who": "John",
                                                     "when": "2026-12-11T00:00:00-05:00"})
    open(rec, "w").write(tool.dump_record(fm, tool.write_setup_block(body, block)))
    open(os.path.join(home, ".vault-sync.yaml"), "w").write(f"version: 1\ninclude: [{json.dumps(rel, ensure_ascii=False)}]\n")


@pytest.mark.parametrize("name", ["talk notes.mp4", "talk notes.mp4"])
def test_round11_a_confirmed_include_stays_left_out_and_is_reported(tool, env, app, capsys, name):
    """Include is not built in this cycle (John, 2026-12-11): the path stays left out in both forms, and the run
    prints and records it as pending."""
    path = repo_livesync_vault(tool, env, app)
    with open(os.path.join(path, name), "wb") as f:
        f.truncate(21 * 1024 * 1024)
    git(path, "add", name)
    run(tool, path, capsys)
    confirm_include(tool, env, path, name)
    code, out = run(tool, path, capsys)
    assert code == 0, out
    joined = data_json(path, "obsidian-livesync")["syncIgnoreRegEx"]
    assert js_misses(joined, [name, tool.obsidian_name(name)], tool) == []
    assert f"include not built yet: {name} stays left out" in out
    fm, _block, _ = record_of(tool, env, path)
    assert fm["filter_include_pending"] == [name]


LEAK_CASES = {
    # the verifier's round-10 cases: each ends with every left-out path still left out
    "B": dict(files={"a b.mov": 21, "a b.mov": 1}, include="a b.mov", vault_file="leave_out: ['a b.mov']",
              kept_out=["a b.mov", "a b.mov"]),
    "C": dict(files={"a b.mov": 21, "a b.mov": 22}, include="a b.mov", kept_out=["a b.mov", "a b.mov"]),
    "D": dict(photos="my repo", nested="my repo", include="my repo",
              kept_out=["my repo/IMG_0000.jpg", "my repo/x.md"]),
    "E": dict(files={"a\\b.mov": 21, "a/b.mov": 21}, include="a\\b.mov", kept_out=["a\\b.mov", "a/b.mov"]),
    "F": dict(files={"Secrets/keys.md": 0}, include="Secrets", vault_file="extra: ['^Secrets(\\/|$)']",
              kept_out=["Secrets/keys.md"]),
    "J": dict(files={"a b.mov": 21, "a b.mov": 1}, include="a b.mov", vault_file="leave_out: ['a b.mov']",
              kept_out=["a b.mov", "a b.mov"], git=True),
    "O": dict(files={"Secrets/keys.md": 0}, include="Secrets", vault_file="extra: ['^Secrets\\/']",
              kept_out=["Secrets/keys.md"]),
    "Q": dict(files={"Secrets/keys.md": 0}, include="Secrets", record_extra='["^Secrets\\\\/"]',
              kept_out=["Secrets/keys.md"]),
}


@pytest.mark.parametrize("case", sorted(LEAK_CASES))
def test_round11_the_verifiers_include_cases_leave_everything_out(tool, env, app, capsys, case):
    c = LEAK_CASES[case]
    path = livesync_vault(tool, env, app)
    if c.get("git"):
        git(path, "init", "-q")
    for rel, mb in (c.get("files") or {}).items():
        os.makedirs(os.path.dirname(os.path.join(path, rel)) or path, exist_ok=True)
        with open(os.path.join(path, rel), "wb") as f:
            f.truncate(mb * 1024 * 1024 if mb else 1)
    if c.get("photos"):
        os.makedirs(os.path.join(path, c["photos"]), exist_ok=True)
        for i in range(20):
            open(os.path.join(path, c["photos"], f"IMG_{i:04}.jpg"), "w").write("p")
    if c.get("nested"):
        os.makedirs(os.path.join(path, c["nested"]))
        git(os.path.join(path, c["nested"]), "init", "-q")
        open(os.path.join(path, c["nested"], "x.md"), "w").write("n")
    if c.get("record_extra"):
        rec = os.path.join(env["records"], tool.record_slug(path) + ".md")
        text = open(rec).read()
        open(rec, "w").write(text.replace("filter_extra: []", "filter_extra: " + c["record_extra"]))
    run(tool, path, capsys)
    confirm_include(tool, env, path, c["include"])
    if c.get("vault_file"):
        with open(os.path.join(path, ".vault-sync.yaml"), "a") as f:
            f.write(c["vault_file"] + "\n")
    code, out = run(tool, path, capsys)
    assert code == 0, out
    joined = data_json(path, "obsidian-livesync")["syncIgnoreRegEx"]
    forms = list(dict.fromkeys(c["kept_out"] + [tool.obsidian_name(p) for p in c["kept_out"]]))
    assert js_misses(joined, forms, tool) == []
    assert f"include not built yet: {c['include']} stays left out" in out


@pytest.mark.parametrize("name", [" tax.md", "tax .md", " tax.md", "tax.md "])
def test_round11_a_leave_out_name_with_a_space_at_either_end_is_not_trimmed(tool, env, app, capsys, name):
    path = livesync_vault(tool, env, app)
    open(os.path.join(path, name), "w").write("s")
    open(os.path.join(path, ".vault-sync.yaml"), "w").write(
        f"version: 1\nleave_out: [{json.dumps(name, ensure_ascii=False)}]\n")
    code, out = run(tool, path, capsys)
    assert code == 0, out
    assert js_misses(data_json(path, "obsidian-livesync")["syncIgnoreRegEx"], [name], tool) == []


def test_round11_a_string_filter_extra_is_one_entry(tool, env, app, capsys):
    path = vault(env)
    write_record(env["records"], tool, path, extra='"^late"')
    app.add_vault(path)
    app.install("v", "obsidian-livesync", version="1.0.50", data={"syncIgnoreRegEx": ""})
    app._set_enabled("v", "obsidian-livesync", True)
    code, out = run(tool, path, capsys)
    assert code == 0, out
    entries = data_json(path, "obsidian-livesync")["syncIgnoreRegEx"].split("|[]|")
    assert "^late" in entries and "l" not in entries and "^" not in entries
    assert js_misses("|[]|".join(entries), ["notes/a.md"], tool) == ["notes/a.md"]


def test_round11_a_filter_extra_of_another_type_stops_the_vault(tool, env, app, capsys):
    path = vault(env)
    write_record(env["records"], tool, path, extra="7")
    code, out = run(tool, path, capsys)
    assert code == 2 and "filter_extra is a int" in out


def test_round10_without_node_the_last_neighbour_report_is_kept(tool, env, app, capsys, monkeypatch):
    path = plain_vault(tool, env, app)
    ls = data_json(path, "obsidian-livesync")
    ls["syncIgnoreRegEx"] = "^projects\\/"
    write_json(os.path.join(path, ".obsidian/plugins/obsidian-livesync/data.json"), ls)
    run(tool, path, capsys)
    fm, _block, _ = record_of(tool, env, path)
    assert fm["filter_also_left_out"] == ["projects/plan.md | ^projects\\/"]
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    code, out = run(tool, path, capsys)
    assert code == 0, out
    assert "neighbours not recomputed: node is not installed" in out
    fm, _block, _ = record_of(tool, env, path)
    assert fm["filter_also_left_out"] == ["projects/plan.md | ^projects\\/"]


def test_round10_a_filter_extra_added_after_the_fold_reaches_the_list(tool, env, app, capsys):
    path = vault(env)
    write_record(env["records"], tool, path, extra='["^early/"]')
    app.add_vault(path)
    app.install("v", "obsidian-livesync", version="1.0.50", data={"syncIgnoreRegEx": ""})
    app._set_enabled("v", "obsidian-livesync", True)
    run(tool, path, capsys)                                            # the first fold: ^early/
    rec = os.path.join(env["records"], tool.record_slug(path) + ".md")
    assert tool.read_setup_block(tool.parse_record(open(rec).read())[1]).get("filter_extra_folded")
    text = open(rec).read()
    open(rec, "w").write(text.replace("filter_extra: []", 'filter_extra: ["^late/"]'))
    code, out = run(tool, path, capsys)
    assert code == 0, out
    assert 'moved the record\'s filter_extra ["^late/"] into .vault-sync.yaml' in out
    assert "^late/" in data_json(path, "obsidian-livesync")["syncIgnoreRegEx"].split("|[]|")
    assert yaml.safe_load(open(os.path.join(path, ".vault-sync.yaml")))["extra"] == ["^early/", "^late/"]
    fm, _block, _ = record_of(tool, env, path)
    assert fm["filter_extra"] == []


# ---- the daemon verifier's unproven items, where a few lines prove them

def test_round10_a_settings_write_that_does_not_read_back_is_a_hand_off(tool, env, app, capsys):
    path = vault(env)
    write_record(env["records"], tool, path)
    app.apply_settings = lambda name, pid, settings, hook=None: "OK"   # answers OK, writes nothing
    tool.apply_settings = app.apply_settings
    code, out = run(tool, path, capsys)
    assert code == 1 and "does not read back the values" in out
    _fm, block, _ = record_of(tool, env, path)
    assert "plugin:window-title:template" in block["pending"]          # still announced, settled by the next run


def test_round10_the_setup_tools_record_is_saved_through_a_uniquely_named_temporary_file(tool, env, monkeypatch):
    import tempfile
    path = vault(env)
    write_record(env["records"], tool, path)
    rec = tool.VaultRecord(env["records"], path)
    rec.log("x")
    seen = []
    real = tempfile.mkstemp
    monkeypatch.setattr(tempfile, "mkstemp", lambda **k: seen.append(k) or real(**k))
    assert rec.save()
    assert seen and seen[0]["suffix"] == ".tmp" and seen[0]["prefix"].startswith(".")
    assert not [n for n in os.listdir(env["records"]) if n.endswith(".tmp")]


def test_round10_the_records_filter_code_include_keeps_code(tool, env, app, capsys):
    path = livesync_vault(tool, env, app)
    rec = os.path.join(env["records"], tool.record_slug(path) + ".md")
    text = open(rec).read()
    open(rec, "w").write(text.replace('filter_code: "exclude"', 'filter_code: "include"'))
    code, out = run(tool, path, capsys)
    assert code == 0, out
    assert js_misses(data_json(path, "obsidian-livesync")["syncIgnoreRegEx"], ["src/x.py"], tool) == ["src/x.py"]
