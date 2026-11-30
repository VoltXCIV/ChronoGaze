from shared.version import read_version, version_label


def test_version_label(tmp_path):
    (tmp_path / "VERSION").write_text("1.2.3\n", encoding="utf-8")
    assert read_version(tmp_path) == "1.2.3"
    assert version_label(tmp_path) == "v1.2.3"


def test_missing_or_empty_version_file(tmp_path):
    assert version_label(tmp_path) == "dev"
    (tmp_path / "VERSION").write_text("\n", encoding="utf-8")
    assert version_label(tmp_path) == "dev"
