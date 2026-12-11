"""Rule B as an allow-list (round 4; the lead designer's decision after the verifier's round 3): a file may sync only
when git lists it as tracked, or untracked and not ignored, compared in composed (NFC) form; git runs with every
GIT_* variable removed; any exit other than 0, anything on stderr, or an answer for another repository than the one
whose .git is nearest above the vault stops the run. Every fixture is a real repository on the real file system."""
import os
import re
import stat
import subprocess
import unicodedata

import pytest

from setup_harness import RULES, git, load_tool


@pytest.fixture(scope="module")
def tool():
    return load_tool()


def NFD(text):
    return unicodedata.normalize("NFD", text)


def touch(root, rel, text="x"):
    path = os.path.join(str(root), rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    return path


def left_out(result, rel, is_dir=False):
    s = rel + ("/" if is_dir else "")
    return any(re.search(e, s) for e in result["entries"])


def scrubbed():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def test_an_nfd_name_matched_by_an_ignore_pattern_is_left_out(tool, tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / ".gitignore").write_text("*secret.md\n")
    name = NFD("résumé-secret.md")
    touch(tmp_path, name)
    touch(tmp_path, NFD("café-notes.md"))              # accented and not ignored: still syncs
    r = tool.compute_left_out(str(tmp_path), RULES)
    assert left_out(r, name) and left_out(r, unicodedata.normalize("NFC", name))
    assert not left_out(r, NFD("café-notes.md"))


def test_a_file_inside_an_ignored_accented_folder_is_left_out(tool, tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / ".gitignore").write_text("privé/\n")
    touch(tmp_path, NFD("privé") + "/plan.md")
    r = tool.compute_left_out(str(tmp_path), RULES)
    assert left_out(r, NFD("privé") + "/plan.md")
    assert left_out(r, unicodedata.normalize("NFC", "privé") + "/plan.md")
    assert tool.path_entry(NFD("privé"), True) in r["entries"]       # left out as its folder, not file by file
    assert not any(e.endswith("plan\\.md$") for e in r["entries"])


def test_a_broken_repository_inside_a_parent_repository_stops(tool, tmp_path):
    """Git skips the vault's broken repository and answers for the parent: the vault's own exclude would be lost."""
    git(tmp_path, "init", "-q")
    vault = tmp_path / "vault"
    vault.mkdir()
    git(vault, "init", "-q")
    (vault / ".git" / "info").mkdir(exist_ok=True)
    (vault / ".git" / "info" / "exclude").write_text("secret.md\n")
    touch(vault, "secret.md")
    (vault / ".git" / "HEAD").write_text("garbage\n")
    with pytest.raises(tool.Stop) as caught:
        tool.compute_left_out(str(vault), RULES)
    assert "rule B cannot be computed" in str(caught.value)


def test_an_unreadable_gitignore_stops(tool, tmp_path):
    git(tmp_path, "init", "-q")
    touch(tmp_path, "secret.md")
    gi = tmp_path / ".gitignore"
    gi.write_text("secret.md\n")
    os.chmod(gi, 0)
    try:
        with pytest.raises(tool.Stop) as caught:
            tool.compute_left_out(str(tmp_path), RULES)
        assert "rule B cannot be computed" in str(caught.value)
    finally:
        os.chmod(gi, stat.S_IRUSR | stat.S_IWUSR)


def test_git_dir_and_work_tree_in_the_environment_are_ignored(tool, tmp_path, monkeypatch):
    other = tmp_path / "other"
    other.mkdir()
    git(other, "init", "-q")
    vault = tmp_path / "vault"
    vault.mkdir()
    git(vault, "init", "-q")
    (vault / ".gitignore").write_text("secret.md\n")
    touch(vault, "secret.md")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    r = tool.compute_left_out(str(vault), RULES)
    assert left_out(r, "secret.md")


def test_an_ignored_ancestor_folder_stops_with_the_ignore_file_and_line(tool, tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / ".gitignore").write_text("# notes\narchive/\n")
    vault = tmp_path / "archive" / "vault"
    touch(vault, "a.md")
    with pytest.raises(tool.Stop) as caught:
        tool.compute_left_out(str(vault), RULES)
    message = str(caught.value)
    assert "the folder archive/ above the vault (.gitignore:2:archive/)" in message
    assert "remove that line" in message and "fatal" not in message


MIXED = {
    ".gitignore": "*.log\n!keep.log\nbuild-out/\n/top-only.txt\nsecret*\n**/cache/\n*.tmp\n",
    "a.md": "", "b/c.md": "", "b/d.log": "", "b/keep.log": "", "build-out/x.js": "", "build-out/y/z.js": "",
    "top-only.txt": "", "sub/top-only.txt": "", "secret-plan.md": "", "notes/secret.md": "", "x/cache/c.bin": "",
    "x/y/cache/d.bin": "", "w.tmp": "", "v/w.tmp": "", NFD("é/ü.md"): "", NFD("é/ü.log"): "", "tracked.log": "",
    "z/z.md": "", "docs/readme.md": "",
}


def test_property_nothing_git_ignores_is_missing_from_the_list(tool, tmp_path):
    """On a repository of twenty mixed files: every path `git check-ignore` reports as ignored is left out, and
    every path it does not is not left out by rule B (the allow-list keeps what git keeps)."""
    git(tmp_path, "init", "-q")
    for rel, text in MIXED.items():
        touch(tmp_path, rel, text)
    git(tmp_path, "add", "-f", "tracked.log")            # tracked although it matches *.log: git keeps it, so it syncs
    r = tool.compute_left_out(str(tmp_path), RULES)
    files = [os.path.relpath(os.path.join(d, f), tmp_path) for d, ds, fs in os.walk(tmp_path) if ".git" not in d.split(os.sep) for f in fs]
    assert len(files) == 20
    for rel in files:
        out = subprocess.run(["git", "-C", str(tmp_path), "check-ignore", "-q", "--", rel], env=scrubbed(),
                             capture_output=True)
        by_b = any(re.search(e, rel) for e, why in r["reasons"].items()
                   if why.startswith("B:") and e not in r["widened"])   # a widened entry may catch a neighbour (round 8)
        if out.returncode == 0:
            assert left_out(r, rel), f"ignored by git but not left out: {rel}"
        else:
            assert not by_b, f"kept by git but left out by rule B: {rel}"
