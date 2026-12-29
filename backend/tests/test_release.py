"""scripts/kms_release.py: closing Unreleased into a monthly release, and the version files."""

import datetime as dt
import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "kms_release.py"

CHANGELOG = """# Changelog

Intro.

## [Unreleased]

### Before you update
- Rename `OLD_SETTING` to `NEW_SETTING` in `.env`.

### Added
- **Something new.** It does a thing.

## [2027.1.0] - 2027-01-01

### Fixed
- An old fix.
"""


@pytest.fixture
def rel(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("kms_release_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    (tmp_path / "CHANGELOG.md").write_text(CHANGELOG)
    (tmp_path / "version.py").write_text('"""Doc."""\n\nVERSION = "2027.1.0"\n')
    (tmp_path / "package.json").write_text(json.dumps({"name": "x", "version": "2027.1.0"}))
    (tmp_path / "package-lock.json").write_text(json.dumps(
        {"name": "x", "version": "2027.1.0", "packages": {"": {"name": "x", "version": "2027.1.0"}}}))
    monkeypatch.setattr(mod, "CHANGELOG", tmp_path / "CHANGELOG.md")
    monkeypatch.setattr(mod, "BACKEND_VERSION", tmp_path / "version.py")
    monkeypatch.setattr(mod, "PACKAGE", tmp_path / "package.json")
    monkeypatch.setattr(mod, "LOCK", tmp_path / "package-lock.json")
    monkeypatch.setattr(mod, "ROOT", tmp_path)
    return mod


def test_next_version_counts_patches_within_the_month(rel):
    assert rel.next_version(dt.date(2027, 1, 20)) == "2027.1.1"
    assert rel.next_version(dt.date(2027, 2, 1)) == "2027.2.0"


def test_prepare_closes_unreleased_and_sets_every_version_file(rel, capsys):
    rel.main(["prepare", "2027.2.0", "--date", "2027-02-01"])
    text = rel.CHANGELOG.read_text()
    assert "## [Unreleased]\n\n## [2027.2.0] - 2027-02-01\n\n### Before you update" in text
    assert rel.section_body(text, "Unreleased").strip() == ""
    assert "Something new" in rel.section_body(text, "2027.2.0")
    assert "An old fix" in rel.section_body(text, "2027.1.0")
    assert rel.current() == "2027.2.0"
    assert json.loads(rel.PACKAGE.read_text())["version"] == "2027.2.0"
    assert json.loads(rel.LOCK.read_text())["packages"][""]["version"] == "2027.2.0"
    rel.main(["check", "--tag", "v2027.2.0"])
    assert "ok: 2027.2.0" in capsys.readouterr().out


def test_prepare_refuses_an_empty_unreleased_or_a_used_version(rel):
    with pytest.raises(SystemExit):
        rel.main(["prepare", "2027.1.0"])
    rel.main(["prepare", "2027.2.0"])
    with pytest.raises(SystemExit):
        rel.main(["prepare", "2027.2.1"])


def test_notes_prints_one_release(rel, capsys):
    rel.main(["notes", "v2027.1.0"])
    assert capsys.readouterr().out.strip() == "### Fixed\n- An old fix."


def test_check_catches_mismatched_versions_and_tags(rel):
    rel.PACKAGE.write_text(json.dumps({"version": "2026.12.0"}))
    with pytest.raises(SystemExit):
        rel.main(["check"])
    rel.PACKAGE.write_text(json.dumps({"version": "2027.1.0"}))
    with pytest.raises(SystemExit):
        rel.main(["check", "--tag", "v2027.1.1"])
