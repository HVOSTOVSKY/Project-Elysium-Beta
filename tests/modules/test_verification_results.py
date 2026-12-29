"""A check result applies to the examined files and the current revision only."""
import logging
from types import SimpleNamespace as NS

import pytest

from plugins.verify import plugin as verify


@pytest.fixture
def checker():
    obj = verify.VerifyPlugin.__new__(verify.VerifyPlugin)
    obj.enabled = obj.autocheck = True
    obj.timeout = 30
    obj.touched, obj.verified = set(), set()
    obj._red, obj.recent = {}, []
    obj.log = logging.getLogger("check")
    obj._run_hint = lambda *a: ""
    return obj


def event():
    data = dict(side_effects=True, ok=True, result="saved", session="local")
    return NS(data=data, get=data.get)


def test_explicit_all_skipped_is_not_success(tmp_path, checker):
    file = tmp_path / "file.xyz"
    file.touch()
    result = checker.verify_code(str(file))
    assert "Всё зелёное" not in result
    assert not checker.last_report.passed and file not in checker.verified


def test_failed_recheck_invalidates_previous_success(tmp_path, checker):
    file = tmp_path / "data.json"
    file.write_text("{}")
    checker.verify_code(str(file))
    assert checker.last_report.passed and file in checker.verified
    file.write_text("{")
    checker.verify_code(str(file))
    assert not checker.last_report.passed and file not in checker.verified


def test_directory_result_only_covers_its_python_files(tmp_path, checker, monkeypatch):
    folder = tmp_path / "owner's project"
    folder.mkdir()
    inside = folder / "module.py"
    other = tmp_path / "unrelated.py"
    script = folder / "unchecked.js"
    for file in (inside, other, script):
        file.touch()
    checker.touched.update([inside, other, script])
    checker._red["local"] = {file: ["pending"] for file in checker.touched}
    monkeypatch.setattr(verify.shutil, "which", lambda _: None)
    result = checker.verify_code(str(folder), tests=False)
    assert checker.last_report.passed, result
    assert checker.touched & checker.verified == {inside}
    assert set(checker._red["local"]) == {script, other}


def test_rewrite_with_missing_checker_invalidates_success(tmp_path, checker, monkeypatch):
    file = tmp_path / "site.ts"
    file.touch()
    checker.verified.add(file)
    checker._changed = lambda _: [file]
    monkeypatch.setattr(verify.shutil, "which", lambda _: None)
    checker.note_write(event())
    assert file in checker.touched and file not in checker.verified


def test_failed_linter_without_diagnostics_is_reported(checker, monkeypatch):
    monkeypatch.setattr(verify.shutil, "which", lambda name: name)
    checker._run = lambda argv, *_a, **_kw: (argv[0] == "node", "timed out")
    assert "timed out" in " ".join(checker._script_troubles("<script>go()</script>"))


def test_batch_keeps_one_budget_and_invalidates_unchecked_files(tmp_path, checker, monkeypatch):
    paths = [tmp_path / f"step{i}.py" for i in range(3)]
    for path in paths:
        path.touch()
    checker.verified.update(paths)
    checker._changed = lambda _: paths
    checker._ladder = lambda *a, **k: [verify.Step("синтаксис", ["mock"])]
    elapsed = []
    monkeypatch.setattr(verify, "time", NS(monotonic=lambda: sum(elapsed), time=lambda: 0))
    def run(cmd, cwd, timeout):
        elapsed.append(min(3.0, timeout))
        return True, ""
    checker._run = run
    ev = event()
    checker.note_write(ev)
    assert sum(elapsed) <= verify.CHECK_DEADLINE
    assert checker.touched == set(paths) and paths[-1] not in checker.verified
    assert "verify_code" in ev.data["result"]


def test_missing_input_replaces_last_report(tmp_path, checker):
    file = tmp_path / "gone.json"
    file.write_text("{}")
    checker.verify_code(str(file))
    file.unlink()
    assert "ОШИБКА" in checker.verify_code(str(file))
    assert file not in checker.verified and not checker.last_report.passed


def test_review_alone_preserves_verified_result(tmp_path, checker, monkeypatch):
    from plugins.verify import review

    file = tmp_path / "data.json"
    file.write_text("{}")
    checker.verify_code(str(file))
    monkeypatch.setattr(review, "diff_of", lambda *_: "")
    checker.code_review(str(file))
    assert file in checker.verified
