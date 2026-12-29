"""Check valid splits, rejected plans and recovery after interrupted writes."""

import importlib
import json
import sys

import pytest

from tools import split_class


@pytest.fixture
def plan(tmp_path, monkeypatch):
    package = tmp_path / "sample_split_pkg"
    package.mkdir()
    (package / "__init__.py").write_text("")
    src = package / "core.py"
    src.write_text("""class Sample:
    @staticmethod
    def double(value):
        return value * 2

    def label(self):
        return "Sample.value", self.double(4)
""")
    spec = {
        "source": str(src),
        "class": "Sample",
        "mixins": [
            {
                "module": "calc",
                "class": "Calc",
                "doc": "Вычисления",
                "members": ["double"],
            }
        ],
    }
    file = tmp_path / "plan.json"
    monkeypatch.setattr(sys, "argv", ["split", str(file)])
    monkeypatch.syspath_prepend(str(tmp_path))

    def run():
        file.write_text(json.dumps(spec))
        return split_class.main()

    yield package, src, spec, run
    for name in list(sys.modules):
        if name.split(".")[0] == package.name:
            sys.modules.pop(name)


def test_split_preserves_decorators_and_strings(plan):
    package, _, spec, run = plan
    spec["mixins"][0]["members"].append("label")
    assert run() == 0
    module = importlib.import_module(package.name + ".core")
    assert module.Sample().label() == ("Sample.value", 8)
    assert module.Sample.double(2) == 4


@pytest.mark.parametrize("invalid", ["unknown", "duplicate", "external", "existing"])
def test_bad_plan_leaves_package_intact(plan, invalid):
    folder, src, spec, run = plan
    second = dict(
        spec["mixins"][0], module="second", members=["label"], **{"class": "Second"}
    )
    spec["mixins"].append(second)
    if invalid == "unknown":
        second["members"] = ["missing"]
    elif invalid == "duplicate":
        second["members"] = ["double"]
    elif invalid == "external":
        second["module"] = "../other"
    else:
        (folder / "second.py").write_text("value = 17\n")
    before = {p: p.read_bytes() for p in folder.iterdir()}
    with pytest.raises((ValueError, FileExistsError, SystemExit)):
        run()
    assert before == {p: p.read_bytes() for p in folder.iterdir()}
    assert src.is_file() and not (folder.parent / "other.py").exists()


def test_split_keeps_class_decorator_and_trailing_code(plan):
    package, src, _, run = plan
    src.write_text(
        "def mark(cls):\n    cls.tag = 3\n    return cls\n\n@mark\n"
        + src.read_text()
        + "\nAFTER = Sample().label()\n"
    )
    assert run() == 0
    module = importlib.import_module(package.name + ".core")
    assert module.AFTER == ("Sample.value", 8)
    assert module.Sample.tag == 3


def test_move_module_constants_without_imports(plan):
    package, src, spec, run = plan
    src.write_text(
        "MULTIPLIER = 3\n" + src.read_text().replace("value * 2", "value * MULTIPLIER")
    )
    spec["texts"] = {"module": "params", "doc": "Числа", "export": ["MULTIPLIER"]}
    assert run() == 0
    module = importlib.import_module(package.name + ".core")
    assert module.Sample().label() == ("Sample.value", 12)
    assert module.MULTIPLIER == 3


def test_failed_final_replace_keeps_other_files(plan, monkeypatch):
    package, source, _, run = plan
    before = {p: p.read_bytes() for p in package.iterdir()}

    def fail(path, destination):
        assert destination == source and path.is_file()
        raise OSError("диск занят")

    monkeypatch.setattr(type(source), "replace", fail)
    with pytest.raises(OSError, match="диск занят"):
        run()
    assert before == {p: p.read_bytes() for p in package.iterdir()}


def test_multiline_bases_and_cross_mixin_call(plan):
    package, source, spec, run = plan
    changed = source.read_text().replace(
        "class Sample:", "class Sample(\n    object,\n):"
    )
    source.write_text(changed.replace("self.double(4)", "Sample.double(4)"))
    spec["mixins"].append(
        {"module": "extra", "class": "Extra", "doc": "Метка", "members": ["label"]}
    )
    assert run() == 0
    module = importlib.import_module(package.name + ".core")
    assert module.Sample().label() == ("Sample.value", 8)


def test_first_member_assignments_on_one_line_are_not_lost(plan):
    _, source, spec, run = plan
    source.write_text("class Sample:\n    count = 4; size = 5\n")
    spec["mixins"][0]["members"] = ["size"]
    original = source.read_text()
    with pytest.raises(ValueError, match="строк"):
        run()
    assert source.read_text() == original
