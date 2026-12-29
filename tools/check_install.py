"""Check installed console commands under a fresh profile."""

import hashlib
import os
import subprocess
import sys
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def main():
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        home = work / "Профиль 日本語 中文"
        env = dict(os.environ, ELY_HOME=str(home), PYTHONUTF8="1")
        env.pop("PYTHONPATH", None)
        env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")

        def run(*args):
            subprocess.run(args, check=True, cwd=work, env=env, timeout=45)

        run(sys.executable, ROOT / "tools/package_modules.py", "trace", "traits",
            "rss", "--with-vcsl", "--output", work)
        catalog = work / "catalog.json"
        checksum = hashlib.sha256(catalog.read_bytes()).hexdigest()
        run("ely-modules", catalog, "--sha256", checksum, "--vcsl", "--dry-run")
        if home.exists():
            raise RuntimeError("Preview modified the profile")
        run("ely-connect", "--url", "http://127.0.0.1:1234", "--model", "test",
            "--manual", "--save", "--context", "8192")
        run("ely-modules", catalog, "traits", "rss", "--sha256", checksum)
        run("ely-preview", "plugins")
        if {p.name for p in (home / "plugins").iterdir()} != {"traits", "rss"}:
            raise RuntimeError("Unexpected installed module set")
        if (home / "music/samples").exists():
            raise RuntimeError("Unrequested sample directory")
        run(sys.executable, "-I", "-c", """
from ely.app import App
app = App()
try:
    assert app.cfg.model.name == "test" and app.cfg.model.ctx == 8192
    assert {name for name, p in app.registry.plugins.items() if p.instance} == {"traits", "rss"}
finally:
    app.close()
""")


        graph = tomllib.loads((ROOT / "distribution/modules.toml").read_text(encoding="utf8"))
        names = [graph["modules"][key].get("plugin", key)
                 for group in graph["standard"].values() for key in group]
        target = work / "standard"
        run(sys.executable, ROOT / "tools/package_modules.py", *names, "--output", target)
        catalog = target / "catalog.json"
        checksum = hashlib.sha256(catalog.read_bytes()).hexdigest()
        run("ely-modules", catalog, "standard", "--dry-run", "--sha256", checksum)
        if (home / "ely.toml").exists() or (home / "plugins/skills").exists():
            raise RuntimeError("Standard preview modified the profile")
        run("ely-modules", catalog, "standard", "--sha256", checksum)
        run(sys.executable, "-I", "-c", """
from contextlib import closing
import sys
from ely.app import App
with closing(App()) as app:
    assert app.cfg.model.name == "test" and app.cfg.model.ctx == 8192
    assert set(app.registry.plugins) == set(sys.argv[1:]) - {"voice"}
    assert set(app.cfg.plugins.disabled) == {"desktop","fs","git","mcp","sandbox","selfdev","shell"}
    assert all(bool(p.instance) == (k not in app.cfg.plugins.disabled)
               for k, p in app.registry.plugins.items())
    skills = {s.name for s in app.registry.plugins["skills"].instance.all()}
    from ely.i18n import RUSSIAN_SKILLS
    assert len(skills) == 43 and not skills.intersection(RUSSIAN_SKILLS)
    assert set(app.cfg.raw_sections["services"]["enabled"]) == {"daily","scheduler","goals","watchdog","habits"}
""", *names)


if __name__ == "__main__":
    main()
