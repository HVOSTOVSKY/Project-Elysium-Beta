"""Run a slice of source tests, giving each file a fresh temporary profile."""

import argparse
import ast
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def command(file):
    source = file.read_text(encoding="utf8")
    tree = ast.parse(source)
    direct = any(
        isinstance(n, ast.If) and "__main__" in ast.unparse(n.test) for n in tree.body
    )
    counter = any(
        isinstance(n, ast.FunctionDef)
        and n.name == "check"
        or isinstance(n, ast.Name)
        and n.id == "PASS"
        for n in ast.walk(tree)
    )
    if direct and counter:
        return [sys.executable, "-B", str(file)]
    return [
        sys.executable,
        "-B",
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        str(file),
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("start", type=int)
    parser.add_argument("end", type=int)
    a = parser.parse_args()
    files = sorted((ROOT / "tests").glob("test_*.py"))[a.start : a.end]
    if a.start < 0 or a.end <= a.start or not files:
        parser.error("Empty test range")
    failed = 0
    for file in files:
        with tempfile.TemporaryDirectory(prefix="ely-test-") as work:
            module_path = os.pathsep.join(
                map(str, (ROOT / "src", ROOT, ROOT / "tests", ROOT / "plugins"))
            )
            env = dict(
                os.environ,
                HOME=work,
                USERPROFILE=work,
                ELY_HOME=work,
                PYTHONPATH=module_path,
                PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
                XDG_CONFIG_HOME=work,
                XDG_CACHE_HOME=work,
                XDG_DATA_HOME=work,
                XDG_STATE_HOME=work,
            )
            env.pop("ELY_PLUGIN_DIR", None)
            result = subprocess.run(command(file), env=env)
            print(file.name, result.returncode, flush=True)
            failed += int(result.returncode != 0)
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
