from shared.version import git_commit, read_version, version_label

SHA = "607dcac3b3b7f39b176f98c359dab4c845a6a33e"


def make_repo(tmp_path, version="1.2.3", head="ref: refs/heads/main\n"):
    if version is not None:
        (tmp_path / "VERSION").write_text(version + "\n", encoding="utf-8")
    git = tmp_path / ".git"
    git.mkdir()
    (git / "HEAD").write_text(head, encoding="utf-8")
    return git


def test_loose_branch_ref(tmp_path):
    git = make_repo(tmp_path)
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "refs" / "heads" / "main").write_text(SHA + "\n", encoding="utf-8")
    assert git_commit(tmp_path) == SHA
    assert version_label(tmp_path) == "v1.2.3 · 607dcac"


def test_packed_ref(tmp_path):
    git = make_repo(tmp_path)
    (git / "packed-refs").write_text(
        "# pack-refs with: peeled fully-peeled sorted\n"
        f"11b4c4d16ab47740d76db712abdfcfac07d895b6 refs/remotes/origin/main\n"
        f"{SHA} refs/heads/main\n", encoding="utf-8")
    assert git_commit(tmp_path) == SHA


def test_detached_head(tmp_path):
    make_repo(tmp_path, head=SHA + "\n")
    assert git_commit(tmp_path) == SHA


def test_no_git_and_no_version_file(tmp_path):
    assert git_commit(tmp_path) is None
    assert read_version(tmp_path) == "dev"
    assert version_label(tmp_path) == "dev"


def test_version_without_commit(tmp_path):
    (tmp_path / "VERSION").write_text("2.0.0", encoding="utf-8")
    assert version_label(tmp_path) == "v2.0.0"
