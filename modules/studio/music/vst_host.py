"""Isolate the VST3 host in the DawDreamer Python environment."""
import json
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

RATE = 44100

def _plugin(engine, path: str, state: str):
    import dawdreamer  # noqa: F401 - Probe the environment by importing the dependency
    proc = engine.make_plugin_processor("vst", path)
    if state and Path(state).exists():
        proc.load_state(state)
    return proc

def _apply(proc, params: dict) -> list:
    names = {proc.get_parameter_name(i).strip().lower(): i
             for i in range(proc.get_plugin_parameter_size())}
    done = []
    for key, value in (params or {}).items():
        index = int(key) if str(key).isdigit() else names.get(str(key).strip().lower())
        if index is None:

            index = next((i for n, i in names.items() if str(key).lower() in n), None)
        if index is None:
            done.append({"param": key, "error": "нет такого параметра"})
            continue
        proc.set_parameter(index, float(min(1.0, max(0.0, float(value)))))
        done.append({"param": proc.get_parameter_name(index), "index": index,
                     "value": proc.get_parameter(index)})
    return done

def _render(engine, proc, task) -> None:
    for pitch, vel, start, dur in task["notes"]:
        proc.add_midi_note(int(pitch), int(vel), float(start), max(0.01, float(dur)))
    engine.load_graph([(proc, [])])
    engine.render(float(task["seconds"]))
    audio = engine.get_audio().T.astype(np.float32)
    if audio.ndim != 2 or not audio.size or not np.isfinite(audio).all():
        raise ValueError("Плагин вернул пустой сигнал или неконечные отсчёты")
    if audio.shape[1] == 1:
        audio = np.repeat(audio, 2, axis=1)
    data = (np.clip(audio[:, :2], -1, 1) * 32767).astype("<i2")
    with wave.open(task["out"], "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(data.tobytes())
    print(json.dumps({"ok": True, "peak": float(np.abs(audio).max()) if audio.size else 0.0}))

def _faust(engine, task):
    proc = engine.make_faust_processor("ely")
    proc.num_voices = 24
    proc.faust_libraries_paths = [task["lib"]]
    if task.get("tables"):
        tables = np.fromfile(task["tables"], dtype=np.float32)
        proc.set_soundfiles({"wt": [tables[None, :]]})
    proc.set_dsp(task["dsp"])
    if not proc.compile():
        raise RuntimeError("Faust не скомпилировал инструмент")
    wanted = {str(k): float(v) for k, v in (task.get("params") or {}).items()}
    for desc in proc.get_parameters_description():
        short = desc["name"].rsplit("/", 1)[-1]
        if short in wanted:
            proc.set_parameter(desc["name"], wanted[short])
    return proc

def _save_state(proc, name: str) -> None:
    output = Path(name)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".state-") as tmp:
        pending = Path(tmp) / output.name
        proc.save_state(str(pending))
        if not pending.is_file() or not pending.stat().st_size:
            raise ValueError("Плагин не записал состояние")
        pending.replace(output)

def main() -> None:
    import dawdreamer as daw
    task = json.load(sys.stdin)
    op = task["op"]
    engine = daw.RenderEngine(RATE, 512)
    if op == "faust":
        _render(engine, _faust(engine, task), task)
        return
    proc = _plugin(engine, task["plugin"], task.get("state", ""))
    if op == "render":
        _apply(proc, task.get("params") or {})
        _render(engine, proc, task)
    elif op == "params":
        query = str(task.get("query") or "").lower()
        out = []
        for i in range(proc.get_plugin_parameter_size()):
            name = proc.get_parameter_name(i).strip()
            if not name or name.endswith(": -") or (query and query not in name.lower()):
                continue
            out.append({"index": i, "name": name, "value": round(proc.get_parameter(i), 4),
                        "text": proc.get_parameter_text(i)})
            if len(out) >= int(task.get("limit") or 80):
                break
        print(json.dumps({"ok": True, "params": out,
                          "total": proc.get_plugin_parameter_size()}, ensure_ascii=False))
    elif op == "set":
        done = _apply(proc, task.get("params") or {})
        _save_state(proc, task["save"])
        print(json.dumps({"ok": True, "done": done}, ensure_ascii=False))
    elif op == "editor":
        proc.open_editor()
        _save_state(proc, task["save"])
        print(json.dumps({"ok": True}))
    else:
        print(json.dumps({"ok": False, "error": f"нет операции {op}"}))

if __name__ == "__main__":
    try:
        main()
    except Exception as error:                           # noqa: BLE001 - Return the failure to the host process
        print(json.dumps({"ok": False, "error": f"{type(error).__name__}: {error}"},
                         ensure_ascii=False))
