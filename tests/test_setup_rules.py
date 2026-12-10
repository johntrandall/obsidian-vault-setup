"""The left-out rules A to G, the one-way rule, and the vault's own file (obsidian-vault-lifecycle D2 section 3;
build cycle remake-1, gate G3). Each test names the rule it proves. Run: python3 -m pytest tests/ (no Obsidian).

Fixture folders are made in a temporary folder per test; big files are sparse (their apparent size is what the
rules read), so a "200 MB" folder costs nothing on disk.
"""
import os
import re
import subprocess

import pytest

from setup_harness import RULES, git, load_tool

MB = 1024 * 1024


@pytest.fixture(scope="module")
def tool():
    return load_tool()


@pytest.fixture(autouse=True)
def no_global_git_config(monkeypatch, tmp_path):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)   # the user's global ignore file must not leak into a rule
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


def touch(root, rel, size=10):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.truncate(size)
    return path


def left_out(result, rel, is_dir=False):
    """True when the computed list leaves this path out (any entry matches it, as LiveSync would test it)."""
    s = rel + ("/" if is_dir else "")
    return any(re.search(e, s) for e in result["entries"])


def repo(path):
    git(path, "init", "-q")
    return path


# ---- rule A: the default list

def test_rule_a_default_list_leaves_out_code_tests_renders_and_caches(tool, tmp_path):
    for rel in ("src/a.py", "app/node_modules/x.js", "tests/t.py", "fixtures/f.json", "_renders/r.svg", ".pytest_cache/x"):
        touch(tmp_path, rel)
    touch(tmp_path, "notes/plan.md")
    r = tool.compute_left_out(str(tmp_path), RULES)
    for rel in ("src", "app/node_modules", "tests", "fixtures", "_renders", ".pytest_cache"):
        assert left_out(r, rel, is_dir=True), rel
    assert not left_out(r, "notes/plan.md")
    assert r["reasons"][RULES["default"]["code"][0]].startswith("A:")


def test_rule_a_code_include_keeps_code_and_tests_only(tool, tmp_path):
    touch(tmp_path, "src/a.py")
    touch(tmp_path, "_renders/r.svg")
    r = tool.compute_left_out(str(tmp_path), RULES, code_include=True)
    assert not left_out(r, "src", is_dir=True)
    assert not left_out(r, "tests", is_dir=True)
    assert left_out(r, "_renders", is_dir=True)


def test_the_vault_file_itself_is_always_left_out(tool, tmp_path):
    r = tool.compute_left_out(str(tmp_path), RULES)
    assert left_out(r, ".vault-sync.yaml")


# ---- rule B: what git ignores, whatever its size

def test_rule_b_every_git_ignored_path_is_left_out_whatever_its_size(tool, tmp_path):
    repo(tmp_path)
    (tmp_path / ".gitignore").write_text("connection-details.md\nruns/\n*.secret\n")
    touch(tmp_path, "connection-details.md", 200)          # tiny and Markdown: still left out (B beats E)
    touch(tmp_path, "runs/out.txt", 5)
    touch(tmp_path, "deep/x.secret", 5)
    touch(tmp_path, "notes/a.md")
    r = tool.compute_left_out(str(tmp_path), RULES)
    assert left_out(r, "connection-details.md")
    assert left_out(r, "runs/out.txt")
    assert left_out(r, "deep/x.secret")
    assert not left_out(r, "notes/a.md")
    assert r["reasons"]["^connection-details\\.md$"].startswith("B:")


def test_rule_b_reads_a_gitignore_in_a_folder_that_is_not_a_repository(tool, tmp_path):
    (tmp_path / ".gitignore").write_text("private/\n")
    touch(tmp_path, "private/keys.md")
    r = tool.compute_left_out(str(tmp_path), RULES)
    assert left_out(r, "private/keys.md")
    assert not (tmp_path / ".git").exists()   # no repository made in the vault


# ---- rule C: large single files

def test_rule_c_a_large_file_that_is_not_an_image_pdf_or_media_is_left_out(tool, tmp_path):
    touch(tmp_path, "data/dump.bin", 25 * MB)
    touch(tmp_path, "papers/big.pdf", 25 * MB)
    touch(tmp_path, "data/small.bin", 1 * MB)
    r = tool.compute_left_out(str(tmp_path), RULES)
    assert left_out(r, "data/dump.bin")
    assert r["reasons"]["^data\\/dump\\.bin$"].startswith("C:")
    assert not left_out(r, "papers/big.pdf")
    assert not left_out(r, "data/small.bin")


# ---- rule D: by type

def test_rule_d_databases_logs_and_compiled_objects_are_left_out(tool, tmp_path):
    for rel in ("state/cache.sqlite", "run.log", "lib.so", "x.pyc"):
        touch(tmp_path, rel)
    r = tool.compute_left_out(str(tmp_path), RULES)
    for rel in ("state/cache.sqlite", "run.log", "lib.so", "x.pyc"):
        assert left_out(r, rel), rel
    assert not left_out(r, "notes.md")


# ---- rule E: never left out by size or type

def test_rule_e_markdown_and_small_images_are_never_left_out_by_size(tool, tmp_path):
    touch(tmp_path, "notes/huge.md", 30 * MB)        # rule C would catch any other 30 MB file
    touch(tmp_path, "img/diagram.png", 2 * MB)
    touch(tmp_path, "board.canvas", 25 * MB)
    r = tool.compute_left_out(str(tmp_path), RULES)
    assert not left_out(r, "notes/huge.md")
    assert not left_out(r, "img/diagram.png")
    assert not left_out(r, "board.canvas")


# ---- rule F: the vault's own choices

def test_rule_f_extra_entries_and_leave_out_paths_from_the_vault_file(tool, tmp_path):
    touch(tmp_path, "planner/a.md")
    touch(tmp_path, "family-logins.md")
    touch(tmp_path, "notes/a.md")
    choices = {"extra": ["^planner/"], "code": None, "include": [], "leave_out": ["family-logins.md"]}
    r = tool.compute_left_out(str(tmp_path), RULES, choices)
    assert left_out(r, "planner/a.md")
    assert left_out(r, "family-logins.md")
    assert not left_out(r, "notes/a.md")


# ---- rule G: undecided, left out and listed

def undecided(r):
    return {u["path"]: u for u in r["undecided"]}


def test_rule_g_a_folder_over_100_mb_is_left_out_and_listed(tool, tmp_path):
    for i in range(12):   # twelve 10 MB files: none is caught by rule C, their folder is over 100 MB
        touch(tmp_path, f"exports/batch/f{i}.txt", 10 * MB)
    r = tool.compute_left_out(str(tmp_path), RULES)
    u = undecided(r)
    assert "exports/batch/" in u and u["exports/batch/"]["rule"].startswith("G: a folder over 100")
    assert u["exports/batch/"]["bytes"] == 120 * MB
    assert left_out(r, "exports/batch/f0.txt")
    assert "exports/" not in u   # the smallest folder over the limit is listed, not each parent


def test_rule_g_a_nested_git_repository_is_left_out_and_listed(tool, tmp_path):
    touch(tmp_path, "upstream/lib/readme.md")
    repo(tmp_path / "upstream")
    r = tool.compute_left_out(str(tmp_path), RULES)
    assert undecided(r)["upstream/"]["rule"] == "G: a git repository inside the vault"
    assert left_out(r, "upstream/lib/readme.md")


def test_rule_g_a_folder_of_photographs_is_left_out_and_listed(tool, tmp_path):
    for i in range(RULES["undecided"]["photo_folder_min"]):
        touch(tmp_path, f"photos/closet/IMG_{i:04}.HEIC", 1000)
    touch(tmp_path, "img/a.jpg", 1000)   # one image is not a folder of photographs
    r = tool.compute_left_out(str(tmp_path), RULES)
    assert undecided(r)["photos/closet/"]["rule"].startswith("G: a folder of photographs")
    assert not left_out(r, "img/a.jpg")


def test_rule_g_an_image_over_5_mb_and_media_over_20_mb_are_left_out_and_listed(tool, tmp_path):
    touch(tmp_path, "img/poster.png", 6 * MB)
    touch(tmp_path, "video/talk.mp4", 25 * MB)
    touch(tmp_path, "video/clip.mp4", 5 * MB)
    r = tool.compute_left_out(str(tmp_path), RULES)
    u = undecided(r)
    assert u["img/poster.png"]["rule"].startswith("G: an image over 5")
    assert u["video/talk.mp4"]["rule"].startswith("G: media over 20")
    assert left_out(r, "img/poster.png") and left_out(r, "video/talk.mp4")
    assert not left_out(r, "video/clip.mp4")


def test_rule_b_a_repository_whose_git_fails_stops_with_no_list(tool, tmp_path, monkeypatch):
    """Round 2 (the lead designer's decision): rule B cannot be computed, so no list is computed at all."""
    repo(tmp_path)
    (tmp_path / ".gitignore").write_text("secret.md\n")
    touch(tmp_path, "secret.md")
    monkeypatch.setenv("PATH", str(tmp_path / "no-git-here"))
    with pytest.raises(tool.Stop) as caught:
        tool.compute_left_out(str(tmp_path), RULES)
    assert "rule B cannot be computed" in str(caught.value)


def test_rule_b_no_git_and_nothing_for_git_to_read_is_no_stop(tool, tmp_path, monkeypatch):
    touch(tmp_path, "notes/a.md")
    monkeypatch.setenv("PATH", str(tmp_path / "no-git-here"))
    r = tool.compute_left_out(str(tmp_path), RULES)
    assert not left_out(r, "notes/a.md")


def test_rule_g_a_big_folder_beside_a_big_child_is_left_out_whole(tool, tmp_path):
    """Verifier, round 1, failure 1: 300 MB directly in exports/ and 110 MB in exports/sub/."""
    for i in range(30):
        touch(tmp_path, f"exports/f{i}.txt", 10 * MB)
    for i in range(11):
        touch(tmp_path, f"exports/sub/g{i}.txt", 10 * MB)
    r = tool.compute_left_out(str(tmp_path), RULES)
    u = undecided(r)
    assert "exports/" in u and u["exports/"]["bytes"] == 410 * MB
    assert "exports/sub/" not in u                      # covered by its parent's entry
    assert left_out(r, "exports/f0.txt") and left_out(r, "exports/sub/g0.txt")


def test_rule_g_a_big_child_in_a_small_folder_leaves_out_the_child_only(tool, tmp_path):
    for i in range(5):
        touch(tmp_path, f"exports/f{i}.txt", 10 * MB)
    for i in range(11):
        touch(tmp_path, f"exports/sub/g{i}.txt", 10 * MB)
    r = tool.compute_left_out(str(tmp_path), RULES)
    assert "exports/sub/" in undecided(r) and "exports/" not in undecided(r)
    assert not left_out(r, "exports/f0.txt")


def test_rule_g_a_path_john_confirmed_for_inclusion_is_neither_left_out_nor_listed(tool, tmp_path):
    touch(tmp_path, "img/poster.png", 6 * MB)
    choices = {"extra": [], "code": None, "include": ["img/poster.png"], "leave_out": []}
    r = tool.compute_left_out(str(tmp_path), RULES, choices, confirmed_includes=["img/poster.png"])
    assert "img/poster.png" not in undecided(r)
    assert not left_out(r, "img/poster.png")


def test_an_include_in_the_file_without_a_confirmed_decision_counts_for_nothing(tool, tmp_path):
    touch(tmp_path, "img/poster.png", 6 * MB)
    choices = {"extra": [], "code": None, "include": ["img/poster.png"], "leave_out": []}
    r = tool.compute_left_out(str(tmp_path), RULES, choices, confirmed_includes=[])
    assert left_out(r, "img/poster.png")
    assert ("img/poster.png", "include is not confirmed on the record: left out") in r["refused"]


# ---- the one-way rule

def test_one_way_an_entry_no_longer_computed_stays_on_the_list(tool):
    final, kept, added, dropped = tool.merge_left_out(["^runs\\/", "^old\\/"], False, ["^runs\\/", "^new\\/"], [], [])
    assert final == ["^runs\\/", "^old\\/", "^new\\/"]
    assert added == ["^new\\/"] and dropped == [] and kept == []


def test_one_way_the_plugins_current_entries_are_kept_and_listed_on_a_first_run(tool):
    final, kept, added, dropped = tool.merge_left_out(["^planner/"], True, ["(^|/)src/"], [], [])
    assert final == ["^planner/", "(^|/)src/"]
    assert kept == ["^planner/"]


def test_one_way_only_retired_entries_matched_exactly_are_dropped(tool):
    retired = RULES["retired"]
    near = retired[0] + "x"   # a looser or different entry is never dropped
    final, _kept, _added, dropped = tool.merge_left_out([retired[0], near, retired[1]], True, [], retired, [])
    assert dropped == [retired[0], retired[1]]
    assert final == [near]


def test_one_way_a_confirmed_include_removes_its_own_entry(tool):
    entry = tool.path_entry("photos/closet", True)
    final, _kept, _added, dropped = tool.merge_left_out([entry, "^a\\/"], False, ["^a\\/"], [], ["photos/closet"])
    assert entry not in final and dropped == [entry]


def test_one_way_a_shrunk_folder_is_not_uploaded(tool, tmp_path):
    """The case the council named: a folder under the limit on a later run stays left out."""
    for i in range(12):
        touch(tmp_path, f"exports/f{i}.txt", 10 * MB)
    first = tool.compute_left_out(str(tmp_path), RULES)
    written, _k, _a, _d = tool.merge_left_out([], False, first["entries"], [], [])
    for i in range(6):
        os.unlink(tmp_path / f"exports/f{i}.txt")
    second = tool.compute_left_out(str(tmp_path), RULES)
    assert not left_out(second, "exports", is_dir=True)          # the rules alone would now include it
    final, _k, _a, _d = tool.merge_left_out(written, False, second["entries"], [], [])
    assert any(re.search(e, "exports/f9.txt") for e in final)    # the one-way rule keeps it out


# ---- the vault's own file, read as untrusted

def write_file(tmp_path, text):
    (tmp_path / ".vault-sync.yaml").write_text(text)


def test_vault_file_missing_means_no_choices(tool, tmp_path):
    choices, raw = tool.read_vault_file(str(tmp_path))
    assert raw is None and choices == {"extra": [], "code": None, "include": [], "leave_out": []}


def test_vault_file_good(tool, tmp_path):
    write_file(tmp_path, "version: 1\nextra: ['^planner/']\nleave_out: [family-logins.md]\ninclude: [photos/a]\n")
    choices, raw = tool.read_vault_file(str(tmp_path))
    assert choices["extra"] == ["^planner/"] and choices["leave_out"] == ["family-logins.md"]


@pytest.mark.parametrize("text, words", [
    ("version: 1\nextra: [\n", "does not parse"),
    ("- a\n- b\n", "not a mapping"),
    ("version: 1\nsurprise: yes\n", "unknown keys"),
    ("extra: ['^a/']\n", "no `version: 1`"),
    ("version: 2\n", "no `version: 1`"),
    ("version: 1\nextra: ['(']\n", "not a regular expression"),
    ("version: 1\nextra: ['a|[]|b']\n", "separator"),
    ("version: 1\ncode: maybe\n", "`code` must be"),
    ("version: 1\ninclude: ['../outside']\n", "inside the vault"),
    ("version: 1\nleave_out: ['/etc']\n", "inside the vault"),
    ("version: 1\nextra: '^planner/'\n", "`extra` must be a list"),
    ("version: 1\nextra: [1, 2]\n", "`extra` must be a list"),
    ("version: 1\nextra: ['']\n", "`extra` must be a list"),
])
def test_vault_file_refusals(tool, tmp_path, text, words):
    write_file(tmp_path, text)
    with pytest.raises(tool.Stop) as caught:
        tool.read_vault_file(str(tmp_path))
    assert words in str(caught.value)


def test_vault_file_symbolic_link_refused(tool, tmp_path):
    (tmp_path / "elsewhere.yaml").write_text("version: 1\n")
    os.symlink(tmp_path / "elsewhere.yaml", tmp_path / ".vault-sync.yaml")
    with pytest.raises(tool.Stop) as caught:
        tool.read_vault_file(str(tmp_path))
    assert "symbolic link" in str(caught.value)


def test_settings_omit_list_keeps_plugin_data_per_device_except_the_allow_list(tool, tmp_path):
    os.makedirs(tmp_path / ".obsidian/plugins/desk-only")
    (tmp_path / ".obsidian/plugins/desk-only/manifest.json").write_text('{"id": "desk-only", "isDesktopOnly": true}')
    final, added = tool.settings_omit_list(str(tmp_path), RULES, "\\/node_modules\\/, \\/mine\\/")
    assert final[:2] == ["\\/node_modules\\/", "\\/mine\\/"]          # current entries stay, one way
    data = [e for e in final if e.endswith("data\\.json$")][0]
    assert re.search(data, "/.obsidian/plugins/window-title/data.json")
    assert not re.search(data, "/.obsidian/plugins/track-changes/data.json")
    assert any(re.search(e, ".obsidian/plugins/obsidian-git/main.js") for e in final)
    assert any(re.search(e, ".obsidian/plugins/desk-only/main.js") for e in final)
    assert all("," not in e for e in final)


def test_vault_file_that_is_not_a_plain_file_refused(tool, tmp_path):
    (tmp_path / ".vault-sync.yaml").mkdir()
    with pytest.raises(tool.Stop) as caught:
        tool.read_vault_file(str(tmp_path))
    assert "not a plain file" in str(caught.value)


def test_vault_file_over_64_kb_refused(tool, tmp_path):
    write_file(tmp_path, "version: 1\n# " + "x" * (64 * 1024) + "\n")
    with pytest.raises(tool.Stop) as caught:
        tool.read_vault_file(str(tmp_path))
    assert "over 64 KB" in str(caught.value)


# ---- round 3: rule B fails closed on every git failure in a repository

def secret_repo(tmp_path):
    repo(tmp_path)
    (tmp_path / ".gitignore").write_text("secret-notes.md\n")
    touch(tmp_path, "secret-notes.md")
    touch(tmp_path, "notes/a.md")
    return tmp_path


def break_config(path):
    (path / ".git" / "config").write_text("[core\n bad = \n")


def break_extension(path):
    git(path, "config", "core.repositoryformatversion", "1")
    git(path, "config", "extensions.nosuchextension", "true")


def break_head(path):
    (path / ".git" / "HEAD").write_text("garbage\n")


def break_gitfile(path):
    import shutil as _shutil
    _shutil.rmtree(path / ".git")
    (path / ".git").write_text("gitdir: /nonexistent/nowhere\n")


@pytest.mark.parametrize("breakage", [break_config, break_extension, break_head, break_gitfile])
def test_rule_b_any_git_failure_in_a_repository_stops_with_no_list(tool, tmp_path, breakage):
    breakage(secret_repo(tmp_path))
    with pytest.raises(tool.Stop) as caught:
        tool.compute_left_out(str(tmp_path), RULES)
    assert "rule B cannot be computed" in str(caught.value)


def test_rule_b_gits_dubious_ownership_refusal_stops_with_no_list(tool, tmp_path, monkeypatch):
    secret_repo(tmp_path)
    real = subprocess.run

    def refusing(argv, *a, **k):
        if argv[:1] == ["git"] and "rev-parse" in argv:
            return subprocess.CompletedProcess(argv, 128, "", "fatal: detected dubious ownership in repository at '/x'")
        return real(argv, *a, **k)

    monkeypatch.setattr(tool.subprocess, "run", refusing)
    with pytest.raises(tool.Stop) as caught:
        tool.compute_left_out(str(tmp_path), RULES)
    assert "dubious ownership" in str(caught.value)


def test_rule_b_a_vault_inside_a_repository_reads_the_parents_ignore_files(tool, tmp_path):
    repo(tmp_path)
    (tmp_path / ".gitignore").write_text("secret-notes.md\n")
    touch(tmp_path, "vault/secret-notes.md")
    touch(tmp_path, "vault/notes/a.md")
    r = tool.compute_left_out(str(tmp_path / "vault"), RULES)
    assert left_out(r, "secret-notes.md")
    assert not left_out(r, "notes/a.md")


def test_rule_b_a_vault_its_parent_repository_ignores_whole_stops(tool, tmp_path):
    repo(tmp_path)
    (tmp_path / ".gitignore").write_text("vault/\n")
    touch(tmp_path, "vault/secret-notes.md")
    with pytest.raises(tool.Stop) as caught:
        tool.compute_left_out(str(tmp_path / "vault"), RULES)
    message = str(caught.value)
    assert "git ignores the vault's folder (.gitignore:1:vault/)" in message
    assert "remove that line" in message and "record the vault as not synced" in message


def test_rule_b_a_vault_inside_a_broken_parent_repository_stops(tool, tmp_path):
    repo(tmp_path)
    (tmp_path / ".gitignore").write_text("secret-notes.md\n")
    touch(tmp_path, "vault/secret-notes.md")
    break_head(tmp_path)
    with pytest.raises(tool.Stop):
        tool.compute_left_out(str(tmp_path / "vault"), RULES)


def test_rule_b_a_gitignore_outside_any_repository_with_no_git_stops(tool, tmp_path, monkeypatch):
    (tmp_path / ".gitignore").write_text("private/\n")
    touch(tmp_path, "private/keys.md")
    monkeypatch.setenv("PATH", str(tmp_path / "no-git-here"))
    with pytest.raises(tool.Stop) as caught:
        tool.compute_left_out(str(tmp_path), RULES)
    assert "rule B cannot be computed" in str(caught.value)


def test_rule_f_a_leave_out_folder_is_left_out_whole(tool, tmp_path):
    touch(tmp_path, "planner/2026/a.md")
    touch(tmp_path, "notes/a.md")
    choices = {"extra": [], "code": None, "include": [], "leave_out": ["planner"]}
    r = tool.compute_left_out(str(tmp_path), RULES, choices)
    assert left_out(r, "planner/2026/a.md")
    assert r["reasons"]["^planner\\/"].startswith("F:")
    assert not left_out(r, "notes/a.md")


def test_the_vault_file_is_never_written_over_a_change_made_while_it_was_read(tool, tmp_path):
    write_file(tmp_path, "version: 1\n")
    _choices, raw = tool.read_vault_file(str(tmp_path))
    write_file(tmp_path, "version: 1\nleave_out: [x]\n")   # someone edits it meanwhile
    with pytest.raises(tool.Stop) as caught:
        tool.write_vault_file(str(tmp_path), raw, {"extra": ["^backups/"]})
    assert "changed while setup was reading it" in str(caught.value)
    assert "leave_out" in (tmp_path / ".vault-sync.yaml").read_text()


def _fail_ignore_query(tool, monkeypatch):
    """git answers rev-parse and init, then fails the ignore query itself (exit 128)."""
    real = subprocess.run

    def failing(argv, *a, **k):
        if argv[:1] == ["git"] and "ls-files" in argv:
            return subprocess.CompletedProcess(argv, 128, "", "fatal: index file corrupt")
        return real(argv, *a, **k)

    monkeypatch.setattr(tool.subprocess, "run", failing)


def test_rule_b_the_ignore_query_failing_in_a_repository_stops(tool, tmp_path, monkeypatch):
    secret_repo(tmp_path)
    _fail_ignore_query(tool, monkeypatch)
    with pytest.raises(tool.Stop) as caught:
        tool.compute_left_out(str(tmp_path), RULES)
    assert "could not list what the repository ignores" in str(caught.value)


def test_rule_b_the_ignore_query_failing_outside_a_repository_stops(tool, tmp_path, monkeypatch):
    (tmp_path / ".gitignore").write_text("private/\n")
    touch(tmp_path, "private/keys.md")
    _fail_ignore_query(tool, monkeypatch)
    with pytest.raises(tool.Stop) as caught:
        tool.compute_left_out(str(tmp_path), RULES)
    assert "could not read the .gitignore files" in str(caught.value)
