"""Check the native editor, factory patches, installer and cross-process persistence."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "desktop/app/src/daw/forge/flux"


def check(binary, work):
    work = work.resolve(strict=True)
    env = dict(os.environ, HOME=str(work), ELY_HOME=str(work / "empty"), ELYSIUM_DESKTOP_RENDERER=str(binary),
               XDG_CONFIG_HOME=str(work / "config"), XDG_CACHE_HOME=str(work / "cache"))
    for key in list(env):
        if key.startswith("ELY_") and key != "ELY_HOME":
            env.pop(key)
    env.pop("PYTHONPATH", None)

    def run(*args, **values):
        return subprocess.check_output(args, cwd=work, env=env | values, timeout=180,
                                       text=True, encoding="utf8")

    def catalog(home):
        return json.loads(run(binary, "--forge-catalog", ELY_HOME=str(home)))

    data = catalog(work / "empty")
    expected = {p.stem: {line.split("\t")[0] for line in p.read_text(encoding="utf8").splitlines()}
                for p in BANK.glob("*.tsv")}
    if set(data) != set(expected) or len(data) != 9:
        raise ValueError("Missing synth or bank")
    for key in sorted(expected):
        if key != "orfey" and expected[key] != set(data[key]["presets"]):
            raise ValueError(f"Factory presets differ for {key}")
    maps = json.loads((ROOT / "resources/daw/vcsl/instruments.json").read_text(encoding="utf8"))
    samples = work / "fixtures/music/samples/VCSL"
    for path, value in maps.items():
        output = samples / path
        if not output.resolve().is_relative_to(samples) or output.suffix != ".sfz":
            raise ValueError("Unexpected instrument path")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(value, encoding="utf8")
    actual = set(catalog(work / "fixtures")["orfey"]["presets"])
    required = {name for name in expected["orfey"] if " · VCSL · " in name}
    if len(required) < 184 or not required.issubset(actual):
        raise ValueError("Missing VCSL mappings")
    print(len(data), "synths,", sum(len(x) for x in expected.values()), "factory presets,",
          len(required), "VCSL mappings (metadata only)")
    print(run(sys.executable, ROOT / "tools/check_studio.py").strip())
    profile = work / "isolated profile"
    run(sys.executable, ROOT / "install.py", "--home", profile, "--channels", "workstation",
        "--workstation-binary", binary, "--modules", "studios,gm,memory,goals,skills,router,models,verify,will",
        "--inference", "ollama", "--model", "local", "--yes", "--locale", "en")
    installed = profile / "bin" / ("elysium-desktop.exe" if sys.platform=="win32" else "elysium-desktop")
    if json.loads(run(installed, "--forge-catalog", ELY_HOME=str(profile))) != data:
        raise ValueError("Installed editor changed the factory bank")
    launcher = profile / "run.py"
    run(sys.executable, "-I", launcher, "ask", "/gm new port | Island | Rescue | Iris | Mystery")
    run(sys.executable, "-I", launcher, "ask", "/gm do port travel Coast")
    saved = run(sys.executable, "-I", launcher, "ask", "/gm port")
    if "Coast" not in saved or "Iris" not in saved:
        raise ValueError("Campaign did not survive a restart")
    print("Installed editor and persistent campaign OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        check(args.binary.resolve(strict=True), Path(work))
