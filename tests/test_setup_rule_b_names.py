"""Rule B, round 5 (the verifier's round 4 and the lead designer's attack list): symbolic links judged by their own
name and never followed, git's output read as bytes and split on NUL only, case folded on a volume that ignores case,
and one test per way a name on disk can differ from, or be missing from, git's listing. All on real repositories on
the real file system; the report's table "Rule B, attacked" points at each test."""
import os
import re

import pytest

from setup_harness import RULES, git, load_tool


@pytest.fixture(scope="module")
def tool():
    return load_tool()


def touch(root, rel, text="x"):
    path = os.path.join(str(root), rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    return path


def left_out(result, rel, is_dir=False):
    s = rel + ("/" if is_dir else "")
    return any(re.search(e, s) for e in result["entries"])


def by_b(result, rel):
    """Left out by one of rule B's exact entries (a widened entry may also catch a neighbour, by design: round 8)."""
    return any(re.search(e, rel) for e, why in result["reasons"].items()
               if why.startswith("B:") and e not in result.get("widened", {}))


@pytest.fixture
def outside(tmp_path):
    """Content outside the vault that a link points at."""
    out = tmp_path / "outside"
    touch(out, "secret-dir/inside.md")
    touch(out, "secret-file.md")
    return out


@pytest.fixture
def vault(tmp_path):
    v = tmp_path / "vault"
    v.mkdir()
    git(v, "init", "-q")
    touch(v, "notes/a.md")
    return v


# ---- symbolic links (the verifier's failure)

def test_an_ignored_link_to_a_file_is_left_out_by_its_name(tool, vault, outside):
    (vault / ".gitignore").write_text("file-link\n")
    os.symlink(outside / "secret-file.md", vault / "file-link")
    r = tool.compute_left_out(str(vault), RULES)
    assert left_out(r, "file-link") and by_b(r, "file-link")


def test_an_ignored_link_to_a_folder_is_left_out_with_everything_beneath_it(tool, vault, outside):
    (vault / ".gitignore").write_text("dir-link\n")
    os.symlink(outside / "secret-dir", vault / "dir-link")
    r = tool.compute_left_out(str(vault), RULES)
    assert left_out(r, "dir-link") and left_out(r, "dir-link/inside.md")
    assert tool.link_entry("dir-link") in r["entries"]


def test_an_ignored_folder_holding_only_a_folder_link_is_left_out(tool, vault, outside):
    (vault / ".gitignore").write_text("links/\n")
    (vault / "links").mkdir()
    os.symlink(outside / "secret-dir", vault / "links" / "l")
    r = tool.compute_left_out(str(vault), RULES)
    assert left_out(r, "links/l/inside.md")


def test_a_tracked_link_still_syncs(tool, vault, outside):
    os.symlink(outside / "secret-dir", vault / "cards")
    git(vault, "add", "cards")
    r = tool.compute_left_out(str(vault), RULES)
    assert not left_out(r, "cards") and not left_out(r, "cards/inside.md")


def test_an_untracked_link_git_does_not_ignore_still_syncs(tool, vault, outside):
    os.symlink(outside / "secret-file.md", vault / "shared.md")
    r = tool.compute_left_out(str(vault), RULES)
    assert not left_out(r, "shared.md")


def test_a_broken_link_git_ignores_is_left_out(tool, vault):
    (vault / ".gitignore").write_text("dangling\n")
    os.symlink("/nonexistent/target", vault / "dangling")
    r = tool.compute_left_out(str(vault), RULES)
    assert left_out(r, "dangling")


# ---- names read as bytes

def test_names_with_a_line_feed_and_a_carriage_return_are_told_apart(tool, vault):
    """`a<LF>b.md` ignored, `a<CR>b.md` tracked: read as text, git's CR became LF and the ignored one synced."""
    (vault / ".gitignore").write_text("a?b.md\n")
    touch(vault, "a\nb.md")
    touch(vault, "a\rb.md")
    git(vault, "add", "-f", "a\rb.md")
    r = tool.compute_left_out(str(vault), RULES)
    assert left_out(r, "a\nb.md")
    assert not by_b(r, "a\rb.md")


def test_a_tab_a_leading_dash_and_a_name_ending_in_a_space_or_a_dot(tool, vault):
    (vault / ".gitignore").write_text("secret\\ \nx\\tY.md\n")
    for name in ("secret ", "-dash.md", "ends.", "ends ", "x\tY.md", "plain\tname.md"):
        touch(vault, name)
    r = tool.compute_left_out(str(vault), RULES)
    assert left_out(r, "secret ")
    for name in ("-dash.md", "ends.", "ends ", "plain\tname.md"):
        assert not by_b(r, name), name


# ---- case

def test_a_case_only_rename_on_a_volume_that_ignores_case_keeps_the_notes(tool, vault):
    if not tool.case_insensitive(str(vault)):
        pytest.skip("skipped: this volume is case-sensitive, where git and the disk compare names exactly")
    touch(vault, "Notes/b.md")
    git(vault, "add", "Notes/b.md")
    git(vault, "-c", "user.email=t@example.invalid", "-c", "user.name=t", "commit", "-q", "-m", "notes")
    os.rename(vault / "Notes", vault / "tmp-notes")
    os.rename(vault / "tmp-notes", vault / "notes")
    r = tool.compute_left_out(str(vault), RULES)
    assert not by_b(r, "notes/b.md")


def test_case_is_compared_exactly_where_the_volume_is_case_sensitive(tool):
    key = tool.name_key(False)
    assert key("Notes/a.md") != key("notes/a.md")
    assert tool.name_key(True)("Notes/a.md") == tool.name_key(True)("notes/a.md")


# ---- what else can be missing from git's listing

def test_a_file_created_during_the_run_is_left_out(tool, vault, monkeypatch):
    real = tool.git_allowed

    def then_a_new_file(path):
        listed = real(path)
        touch(vault, "late.md")       # appears after git answered
        return listed

    monkeypatch.setattr(tool, "git_allowed", then_a_new_file)
    r = tool.compute_left_out(str(vault), RULES)
    assert left_out(r, "late.md")


def test_an_ignored_folder_with_a_tracked_file_keeps_only_the_tracked_file(tool, vault):
    (vault / ".gitignore").write_text("build-out/\n")
    touch(vault, "build-out/kept.md")
    touch(vault, "build-out/other.md")
    git(vault, "add", "-f", "build-out/kept.md")
    r = tool.compute_left_out(str(vault), RULES)
    assert not by_b(r, "build-out/kept.md")
    assert left_out(r, "build-out/other.md")


def test_an_empty_folder_gets_no_entry(tool, vault):
    (vault / "empty" / "deeper").mkdir(parents=True)
    r = tool.compute_left_out(str(vault), RULES)
    assert not any("empty" in e for e in r["entries"])


def test_a_hard_link_is_judged_by_its_own_name(tool, vault):
    (vault / ".gitignore").write_text("copy.md\n")
    os.link(vault / "notes" / "a.md", vault / "copy.md")
    r = tool.compute_left_out(str(vault), RULES)
    assert left_out(r, "copy.md") and not left_out(r, "notes/a.md")


def test_a_nested_repository_is_left_out_and_listed(tool, vault):
    inner = vault / "upstream"
    inner.mkdir()
    git(inner, "init", "-q")
    touch(inner, "x.md")
    r = tool.compute_left_out(str(vault), RULES)
    assert left_out(r, "upstream/x.md")
    assert any(u["path"] == "upstream/" and u["rule"].startswith("G:") for u in r["undecided"])


def test_a_submodule_is_left_out_and_listed(tool, vault, tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    git(source, "init", "-q")
    touch(source, "inside.md")
    git(source, "add", "inside.md")
    git(source, "-c", "user.email=t@example.invalid", "-c", "user.name=t", "commit", "-q", "-m", "s")
    git(vault, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(source), "sub")
    assert (vault / "sub" / ".git").is_file()            # a submodule's .git is a file
    r = tool.compute_left_out(str(vault), RULES)
    assert left_out(r, "sub/inside.md")
    assert any(u["path"] == "sub/" and u["rule"].startswith("G:") for u in r["undecided"])


def test_a_hidden_file_git_ignores_is_left_out(tool, vault):
    (vault / ".gitignore").write_text(".env\n")
    touch(vault, ".env", "TOKEN=x")
    r = tool.compute_left_out(str(vault), RULES)
    assert left_out(r, ".env")


def test_a_name_holding_livesyncs_separator_cannot_split_the_list(tool, vault):
    (vault / ".gitignore").write_text("odd*\n")
    touch(vault, "odd|[]|name.md")
    r = tool.compute_left_out(str(vault), RULES)
    assert left_out(r, "odd|[]|name.md")
    assert all("|[]|" not in e for e in r["entries"])


def test_both_comparisons_compose_the_name(tool):
    """The case-sensitive comparison is not reached on this Mac's case-insensitive volume, so it is tested here
    directly: a decomposed and a composed name are the same name either way."""
    import unicodedata
    nfd, nfc = unicodedata.normalize("NFD", "privé/Résumé.md"), unicodedata.normalize("NFC", "privé/Résumé.md")
    assert tool.name_key(False)(nfd) == tool.name_key(False)(nfc)
    assert tool.name_key(True)(nfd) == tool.name_key(True)(nfc.upper())


def test_a_case_only_match_counts_only_when_the_volume_says_it_is_the_same_file(tool, vault, monkeypatch):
    """Python's fold is wider than some volumes' (ß and SS): a folded match lets a file in only when the volume
    resolves both names to one entry. With that check answering no, the case-renamed notes are left out."""
    if not tool.case_insensitive(str(vault)):
        pytest.skip("skipped: this volume is case-sensitive, where names are compared exactly")
    touch(vault, "Notes/b.md")
    git(vault, "add", "Notes/b.md")
    git(vault, "-c", "user.email=t@example.invalid", "-c", "user.name=t", "commit", "-q", "-m", "notes")
    os.rename(vault / "Notes", vault / "tmp-notes")
    os.rename(vault / "tmp-notes", vault / "notes")
    monkeypatch.setattr(tool, "same_entry", lambda a, b: False)
    r = tool.compute_left_out(str(vault), RULES)
    assert by_b(r, "notes/b.md")


def test_on_a_case_sensitive_volume_a_decomposed_name_still_matches_git(tool, vault, monkeypatch):
    """The exact comparison composes the disk name before looking it up; forced here, since this Mac's volume
    takes the case-folded path."""
    import unicodedata
    monkeypatch.setattr(tool, "case_insensitive", lambda path: False)
    (vault / ".gitignore").write_text("*secret.md\n")
    keep = unicodedata.normalize("NFD", "café-notes.md")
    touch(vault, keep)
    touch(vault, unicodedata.normalize("NFD", "résumé-secret.md"))
    r = tool.compute_left_out(str(vault), RULES)
    assert not by_b(r, keep)
    assert left_out(r, unicodedata.normalize("NFD", "résumé-secret.md"))


def test_a_git_ignored_file_in_obsidians_trash_is_left_out(tool, vault):
    (vault / ".gitignore").write_text(".trash/\n")
    touch(vault, ".trash/old-secret.md")
    r = tool.compute_left_out(str(vault), RULES)
    assert left_out(r, ".trash/old-secret.md")


def test_rule_b_writes_its_own_entry_even_where_another_rule_covers_the_path(tool, vault):
    """Round 6, by construction: src/ is on the default list (rule A), and git ignores it; rule B still writes its
    own entry, so its cover never depends on another rule's pattern being read the same way by both engines."""
    (vault / ".gitignore").write_text("src/\n")
    touch(vault, "src/secret.py")
    r = tool.compute_left_out(str(vault), RULES)
    assert r["reasons"].get(tool.path_entry("src", True), "").startswith("B:")
    assert "src/secret.py" in r["must_cover"]
