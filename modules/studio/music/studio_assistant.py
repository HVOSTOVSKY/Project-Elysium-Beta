"""Prepare DAW suggestions for Eliza with read-only access to compositions."""
from __future__ import annotations

import json
import math
import re
import threading
import time

from ely.core.llm import LLM, LLMError

_BUSY = threading.Lock()
_SUMMARY = {"type": "string", "maxLength": 160}
_TICKS = 96
_SOUND = """Adjust the built-in synth as requested. Each control row lists ID, label, minimum,
maximum and current value. Change only necessary controls and consider oscillator and envelope roles."""
_MIDI = """Edit a MIDI phrase. Replace notes only, treating harmony as read-only context.
Each note is [MIDI pitch, onset, duration, velocity 1–127]. Time is integer ticks at 96 per quarter.
Measure onset from phrase start and end each note by duration_ticks. Respect project key and meter.
Compose a new phrase for edit=compose or empty notes. Otherwise preserve the motif while revising.
Return the complete replacement phrase."""
_MASTER = """Propose integer mastering controls based on the measurements.
lo, mid and hi are tenths of a dB from -30 to 30. width is 75–120 percent, neutral at 100.
glue is 0–100 percent, with 0 disabling compression. The engine handles loudness and peak protection."""
_COMMAND = """Choose one DAW action. sound adjusts a loaded internal synth, midi_revise edits the active
pattern, midi_compose writes at the roll cursor, arrange copies selected clips to the playlist cursor,
vocal processes a mixer insert, master uses the current PAT or SONG mode and mix adjusts channel levels.
For sound and MIDI use a channel ID as target. For vocal use an insert ID. Use -1 for implicit selections.
Resolve names from project data. For missing or ambiguous explicit targets choose inspect and ask.
For mix only, changes uses track ID, gain_db in relative tenths of a dB (-30 for a 3 dB cut)
or volume_pct as absolute percent, never both. pan is absolute -100 to 100, mute is Boolean.
Change only requested fields. With inspect report project facts without claiming to have heard or edited audio.
For route supply routes. group directs insert from entirely to bus to. send uses level_pct and pre for
pre-fader. sidechain feeds from to the detector on to. channel directs channel from to insert to.
For find use query.text, query.bpm (0 for any), query.key (empty for any) and query.kind without inserting.
For analyze use target insert ID or -1 for selected. The engine sets initial dynamic EQ, compression and
clipping from measured LUFS, crest factor and spectrum."""
_ACTIONS = ("sound", "midi_revise", "midi_compose", "arrange", "vocal", "master", "mix", "inspect",
            "route", "find", "analyze")
_ROUTE_KINDS = ("group", "send", "sidechain", "channel")

_TOOLS = ("search_cymatics", "insert_from_library", "write_melody_or_chords", "write_drum_pattern",
          "design_synth_patch", "generate_sample", "build_drum_kit", "analyze_mix_metrics", "done")
_PIECES = ("kick", "snare", "clap", "hat", "openhat", "perc", "rim", "808")
_GEN_KINDS = ("kick", "snare", "clap", "hat", "openhat", "perc", "808", "bass", "fx")
_PRODUCER = """Co-produce the track in the open DAW. Return up to 12 ordered calls at once.
Start with timbres, then drums, bass locked to the kick, harmony and melody. Measure before revising.
Write arguments alongside tool. Only design_synth_patch uses params for control values.
search_cymatics(query, category, asset_type audio or midi, key, bpm_min, bpm_max) returns paths via feedback.
insert_from_library(path, track, bar, auto_key, auto_tempo) puts audio on a playlist track or MIDI in a new pattern.
write_melody_or_chords(track, bar, bars, steps) uses scale degrees 1–7, octave -2 to 2, step and dur in
sixteenths, vel 1–127. Use simultaneous steps for chords. Stay in key.
write_drum_pattern(track, bar, bars, hits, swing) takes piece kick, snare, clap, hat, openhat, perc, rim or
808 with step in sixteenths and vel. design_synth_patch(track, synth, preset, params) uses -1 for a new channel.
generate_sample(kind, name) creates a one-shot in the tonic. build_drum_kit(query) makes a 16-pad kit.
Use bar numbers from 1. Use paths and channel IDs only from project data or feedback. Create sounds first
and wait for feedback before writing to new channels. analyze_mix_metrics(bar, bars) provides LUFS, peak,
crest factor, seven bands and conflicts. Never claim you heard the audio. Call done when complete."""
_FIND_KINDS = ("any", "sample", "drums", "loop", "oneshot", "preset")

def _number(lo: float, hi: float, integer: bool = False) -> dict:
    return {"type": "integer" if integer else "number", "minimum": lo, "maximum": hi}

def _object(fields: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": fields, "required": list(fields) if required is None else required,
            "additionalProperties": False}

def _range(value: object, lo: float, hi: float, integer: bool = False) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or (integer and not isinstance(value, int)):
        return False
    return lo <= value <= hi and math.isfinite(value)

def _control_fields(rows: object) -> dict:
    if not isinstance(rows, list) or not 1 <= len(rows) <= 2048:
        raise ValueError("инструмент не передал параметры")
    fields = {}
    for row in rows:
        if (not isinstance(row, list) or len(row) != 5 or not isinstance(row[0], str)
                or not isinstance(row[1], str) or not _range(row[2], -1e7, 1e7)
                or not _range(row[3], row[2], 1e7) or not _range(row[4], row[2], row[3])):
            raise ValueError("неверное описание параметра синтезатора")
        if not row[0] or len(row[0]) > 96 or row[0] in fields:
            raise ValueError("пустой, длинный или повторный id параметра синтезатора")
        fields[row[0]] = _number(row[2], row[3])
    return fields

def _manual_patch(prompt, fields):
    pairs = [item.strip() for item in re.split(r"[;\n]", prompt) if item.strip()]
    if not pairs or not all(re.fullmatch(r"\w+\s*=\s*[-+]?(?:\d+[.,]?\d*|[.,]\d+)", item) for item in pairs):
        return None
    values = {}
    for pair in pairs:
        key, raw = pair.split("=")
        key = key.strip()
        if key in values:
            raise ValueError(f"повтор параметра {key}")
        values[key] = float(raw.replace(",", "."))
    return {"summary": "Локально · точные значения из запроса",
            "params": _validate_values(values, fields, exact=False)}

def _sound_context(context, prompt):
    rows = context.get("controls")
    fields = _control_fields(rows)
    words = set(re.findall(r"[\w]+", prompt.casefold()))
    targets = {"бас": "sub", "саб": "sub", "ярч": "cutoff", "фильтр": "cutoff",
               "атак": "attack", "шир": "width", "гроул": "fm", "воб": "wobble",
               "перегруз": "drive", "резонанс": "resonance", "затух": "decay"}
    words.update(value for stem, value in targets.items() if stem in prompt.casefold())
    effects = {"ревер": "fx_rv_", "эхо": "fx_dl_", "диле": "fx_dl_", "хорус": "fx_ch_",
               "дист": "fx_dist_", "компресс": "fx_cmp_", "фейзер": "fx_ph_",
               **dict.fromkeys(("color", "панч", "сатурац", "середин", "атак", "punch", "saturation", "attack", "mids"), "fx_color_")}
    requested = tuple(prefix for stem, prefix in effects.items() if stem in prompt.casefold())
    essential = {
        "a_on", "a_table", "a_pos", "a_uni", "a_det", "a_level", "b_on", "b_level", "b_oct",
        "sub_on", "sub_level", "e1_a", "e1_d", "e1_s", "e1_r", "f1_on", "f1_cut", "f1_res",
        "l1_sync", "l1_shape", "m1_src", "m1_dst", "m1_amt",
        "tt_table", "tt_fm", "tt_fm_src", "tt_fm_ratio", "tt_char", "tt_char_amt", "tt_throat",
        "tt_sweep", "tt_answer", "tt_snap", "tt_p_fm", "tt_p_rate", "tt_p_shape", "tt_p_mouth",
        "tt_mouth_type", "tt_mouth", "tt_rage", "tt_ott", "tt_sub", "tt_tame", "tt_width",
        "tt_metal", "tt_p_vol", "tt_clip", "tt_body", "tt_air", "tt_rage_mix",
    }

    def score(row):
        key, label = row[:2]
        name = label.partition("(")[0].casefold()
        return (key.casefold() not in words, not key.startswith(requested),
                not words.intersection(re.findall(r"[\w]+", name)), key not in essential,
                key.startswith(("fx_", "fx2_")))

    chosen = []
    budget = 4300
    for key, label, lo, hi, value in sorted(rows, key=score):
        row = [key, label[:96], lo, hi, value]
        budget -= len(json.dumps(row, ensure_ascii=False)) + 1
        if budget < 0 or len(chosen) == 24:
            break
        chosen.append(row)
    return {"instrument": str(context.get("instrument") or "")[:100], "bpm": context.get("bpm"),
            "controls": chosen}, {row[0]: fields[row[0]] for row in chosen}

def _validate_values(values: object, fields: dict, exact: bool) -> dict:
    if not isinstance(values, dict) or not values or (exact and values.keys() != fields.keys()):
        raise ValueError("Элиза вернула неполный набор параметров")
    for key, value in values.items():
        spec = fields.get(key)
        if not spec or not _range(value, spec["minimum"], spec["maximum"], spec["type"] == "integer"):
            raise ValueError(f"параметр {key!r} вне допустимого диапазона")
    return values

def _midi_request(context: dict) -> tuple[dict, int]:
    duration = context.get("duration")
    if not isinstance(duration, (int, float)) or not _range(duration, 0.25, 128):
        raise ValueError("выдели фразу длиной до 128 долей")
    end = math.floor(duration * _TICKS + 1e-6)
    musical_context = dict(context, duration_ticks=end)
    musical_context.pop("duration")
    for key, limit in (("notes", 64), ("harmony", 48)):
        notes = context.get(key, [])
        if not isinstance(notes, list) or len(notes) > limit:
            raise ValueError("слишком много нот в музыкальном контексте")
        packed = []
        for note in notes:
            if (not isinstance(note, dict) or not _range(note.get("start"), -128, 128)
                    or not _range(note.get("dur"), 0.0, 512)
                    or not _range(note.get("pitch"), 0, 127, True)):
                raise ValueError("неверная входная нота")
            vel = note.get("vel")
            velocity = round(vel) if isinstance(vel, (int, float)) and _range(vel, 1, 127) else 100
            packed.append([note["pitch"], round(note["start"] * _TICKS),
                           max(1, round(note["dur"] * _TICKS)), velocity])
        musical_context[key] = packed
    return musical_context, end

def _midi_answer(values: object, end: int) -> list[dict]:
    if not isinstance(values, list) or not 1 <= len(values) <= 64:
        raise ValueError("Элиза должна вернуть от 1 до 64 нот")
    unpacked = []
    for row in values:
        if not isinstance(row, list) or len(row) != 4:
            raise ValueError("неверный формат MIDI-ноты")
        pitch, start, dur, vel = row
        if not (_range(pitch, 0, 127, True) and _range(vel, 1, 127, True)):
            raise ValueError("неверный тон или сила MIDI-ноты")
        if not (_range(start, 0, end - 1, True) and _range(dur, 1, end - start, True)):
            raise ValueError("нота Элизы выходит за выделенные такты")
        unpacked.append({"pitch": pitch, "start": start / _TICKS, "dur": dur / _TICKS, "vel": vel})
    return unpacked

def _producer_calls(values: object) -> list[dict]:

    if not isinstance(values, list) or len(values) > 12:
        raise ValueError("Элиза вернула неверный список вызовов")
    for call in values:
        if not isinstance(call, dict) or call.get("tool") not in _TOOLS:
            raise ValueError("неизвестный инструмент продюсера")
        for row in call.get("steps", []) or []:
            if not isinstance(row, dict) or not _range(row.get("degree"), 1, 7, True):
                raise ValueError("ступень лада — от 1 до 7")
        for row in call.get("hits", []) or []:
            if not isinstance(row, dict) or row.get("piece") not in _PIECES:
                raise ValueError("неизвестный барабан в рисунке")
        params = call.get("params", {})
        if not isinstance(params, dict) or any(not _range(v, -1e7, 1e7) for v in params.values()):
            raise ValueError("параметры синта — числа")
    return values

def _command_ids(context: dict, key: str) -> set[int]:
    rows = context.get(key)
    if not isinstance(rows, list) or len(rows) > 64 or any(
        not isinstance(row, dict) or not _range(row.get("id"), 0, 65535, True) for row in rows
    ):
        raise ValueError("неверный список каналов или вставок проекта")
    return {row["id"] for row in rows}

def _command_result(values: object, tracks: set[int], inserts: set[int], mix_fields: dict) -> dict:
    if (not isinstance(values, dict) or not {"action", "target", "changes"} <= values.keys()
            or not values.keys() <= {"action", "target", "changes", "routes", "query"}):
        raise ValueError("Элиза вернула неполную команду")
    action, target, changes = values["action"], values["target"], values["changes"]
    if action not in _ACTIONS or not _range(target, -1, 65535, True) or not isinstance(changes, list):
        raise ValueError("Элиза вернула неверную команду студии")
    targets = inserts if action in ("vocal", "analyze") else tracks if action in ("sound", "midi_revise", "midi_compose") else set()
    routes = values.get("routes", [])
    if action == "route":
        if not isinstance(routes, list) or not 1 <= len(routes) <= 8:
            raise ValueError("маршрут: от одного до восьми соединений")
        for r in routes:
            if not isinstance(r, dict) or r.get("kind") not in _ROUTE_KINDS:
                raise ValueError("неверный вид соединения")
            src = tracks if r["kind"] == "channel" else inserts
            if r.get("from") not in src or r.get("to") not in inserts or (r["kind"] != "channel" and r["from"] == r["to"]):
                raise ValueError("маршрут указывает на неизвестную или ту же вставку")
            if "level_pct" in r and not _range(r["level_pct"], 0, 100, True):
                raise ValueError("уровень посыла вне 0…100")
    elif routes:
        raise ValueError("маршрут относится только к route")
    query = values.get("query")
    if action == "find":
        if (not isinstance(query, dict) or not isinstance(query.get("text"), str)
                or len(query["text"]) > 80 or query.get("kind", "any") not in _FIND_KINDS
                or ("bpm" in query and not _range(query["bpm"], 0, 300, True))):
            raise ValueError("неверный запрос поиска")
    if target != -1 and target not in targets:
        raise ValueError("команда указывает на неизвестный канал или вставку")
    if (action == "mix" and not 1 <= len(changes) <= 8) or (action != "mix" and changes):
        raise ValueError("неверное число правок баланса")
    seen = set()
    for row in changes:
        if not isinstance(row, dict) or not _range(row.get("track"), 0, 65535, True):
            raise ValueError("в правке баланса не указан канал")
        index = row["track"]
        if index not in tracks or index in seen:
            raise ValueError("в правке баланса указан неизвестный или повторный канал")
        seen.add(index)
        edits = {key: value for key, value in row.items() if key not in ("track", "mute")}
        if len(row) == 1 or ("mute" in row and not isinstance(row["mute"], bool)):
            raise ValueError("неверное состояние канала")
        if "gain_db" in edits and "volume_pct" in edits:
            raise ValueError("выбери один способ изменить громкость канала")
        if edits:
            _validate_values(edits, mix_fields, exact=False)
    return values

def propose(llm: LLM, data: dict, *, language: str = "English") -> dict:
    mode = data.get("mode")
    prompt, context = data.get("prompt"), data.get("context")
    if mode not in ("sound", "midi", "master", "arrange", "vocal", "command", "producer"):
        raise ValueError("неизвестный режим студии")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 1200 or not isinstance(context, dict):
        raise ValueError("опиши задачу для Элизы (до 1200 знаков)")
    if mode == "command":
        tracks, inserts = _command_ids(context, "tracks"), _command_ids(context, "inserts")
        mix_fields = {"gain_db": _number(-240, 120, True), "volume_pct": _number(0, 100, True),
                      "pan": _number(-100, 100, True)}
        row = _object({"track": _number(0, max(tracks, default=0), True),
                       **mix_fields, "mute": {"type": "boolean"}}, ["track"])
        key, instruction = "command", _COMMAND
        route = _object({"kind": {"type": "string", "enum": list(_ROUTE_KINDS)},
                         "from": _number(0, max(tracks | inserts, default=0), True),
                         "to": _number(0, max(inserts, default=0), True),
                         "level_pct": _number(0, 100, True), "pre": {"type": "boolean"}}, ["kind", "from", "to"])
        query = _object({"text": {"type": "string", "maxLength": 80}, "bpm": _number(0, 300, True),
                         "key": {"type": "string", "maxLength": 6},
                         "kind": {"type": "string", "enum": list(_FIND_KINDS)}}, ["text"])
        shape = _object({"action": {"type": "string", "enum": list(_ACTIONS)},
                         "target": _number(-1, max(tracks | inserts, default=0), True),
                         "changes": {"type": "array", "maxItems": 8, "items": row},
                         "routes": {"type": "array", "maxItems": 8, "items": route},
                         "query": query}, ["action", "target", "changes"])
    elif mode == "producer":
        tracks = _command_ids(context, "tracks")
        step = _object({"degree": _number(1, 7, True), "octave": _number(-2, 2, True),
                        "step": _number(0, 255, True), "dur": _number(1, 64, True), "vel": _number(1, 127, True)},
                       ["degree", "step", "dur"])
        hit = _object({"piece": {"type": "string", "enum": list(_PIECES)}, "step": _number(0, 255, True),
                       "vel": _number(1, 127, True)}, ["piece", "step"])
        call = _object({
            "tool": {"type": "string", "enum": list(_TOOLS)},
            "query": {"type": "string", "maxLength": 80}, "category": {"type": "string", "maxLength": 12},
            "asset_type": {"type": "string", "enum": ["", "audio", "midi"]},
            "key": {"type": "string", "maxLength": 6}, "bpm_min": _number(0, 300, True), "bpm_max": _number(0, 300, True),
            "path": {"type": "string", "maxLength": 400}, "track": _number(-1, 255, True),
            "bar": _number(1, 512, True), "bars": _number(1, 32, True),
            "auto_key": {"type": "boolean"}, "auto_tempo": {"type": "boolean"},
            "steps": {"type": "array", "maxItems": 128, "items": step},
            "hits": {"type": "array", "maxItems": 256, "items": hit}, "swing": _number(0, 100, True),
            "synth": {"type": "string", "maxLength": 16}, "preset": {"type": "string", "maxLength": 60},
            "params": {"type": "object", "additionalProperties": {"type": "number"}},
            "kind": {"type": "string", "enum": [""] + list(_GEN_KINDS)}, "name": {"type": "string", "maxLength": 40},
        }, ["tool"])
        key, instruction = "calls", _PRODUCER
        shape = {"type": "array", "maxItems": 12, "items": call}
    elif mode == "sound":
        from .sound_recipes import suggest

        if "=" in prompt:
            patch = _manual_patch(prompt, _control_fields(context.get("controls")))
            if patch:
                return patch
        original = context.get("controls")
        context, fields = _sound_context(context, prompt)
        recipe = suggest(original, prompt)
        if re.match(r"^\s*локально\b", prompt, flags=re.IGNORECASE):
            if recipe:
                return recipe
            raise ValueError("Нет однозначного локального варианта для этого запроса и инструмента.")
        key, instruction = "params", _SOUND
        shape = _object(fields, [])
    elif mode == "midi":
        context, ticks = _midi_request(context)
        key, instruction = "notes", _MIDI

        row = {"type": "array", "items": [_number(0, 127, True), _number(0, ticks - 1, True),
                                           _number(1, ticks, True), _number(1, 127, True)]}
        shape = {"type": "array", "minItems": 1, "maxItems": 64, "items": row}
    elif mode == "vocal":
        fields = {"quiet": _number(-56, -28, True), "range": _number(0, 20, True),
                  "frequency": _number(4200, 10000, True), "sibilance": _number(0, 12, True),
                  "threshold": _number(-35, -10, True), "ratio": _number(1, 5, True)}
        key = "vocal"
        instruction = ("Edit only required integer controls for one vocal insert. quiet and range are "
                       "expander threshold and reduction in dB. frequency and sibilance are the de-esser "
                       "frequency in Hz and maximum cut in dB. threshold and ratio control compression.")
        shape = _object(fields, [])
    elif mode == "arrange":
        clips = context.get("clips")
        if not isinstance(clips, list) or not 1 <= len(clips) <= 48 or any(
            not isinstance(row, list) or len(row) != 5 or row[0] != i
            for i, row in enumerate(clips)
        ):
            raise ValueError("некорректный список клипов для аранжировки")
        key = "clips"
        instruction = ("Select unique clip IDs for the new section. Match instruments by name. "
                       "Rows contain ID, title, track, start and length in beats.")
        shape = {"type": "array", "minItems": 1, "maxItems": len(clips),
                 "items": _number(0, len(clips) - 1, True)}
    else:
        fields = {**{k: _number(-30, 30, True) for k in ("lo", "mid", "hi")},
                  "width": _number(75, 120, True), "glue": _number(0, 100, True)}
        key, instruction = "tone", _MASTER
        shape = _object(fields)
    payload = json.dumps(context, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if len(payload) > 16000:
        raise ValueError("слишком большой музыкальный контекст")
    messages = [
        {"role": "system", "content": "You are Eliza in Euterpe. " + instruction
         + f" Explain the proposal in summary in one short sentence in {language}. Return JSON only."},
        {"role": "user", "content": f"Request: {prompt.strip()}\nProject data: {payload}"},
    ]
    if not _BUSY.acquire(blocking=False):
        raise ValueError("Элиза уже готовит предложение для студии")
    try:
        result = llm.chat_json(messages, _object({"summary": _SUMMARY, key: shape}),
                               max_tokens=1500 if mode == "midi" else 2600 if mode == "producer" else 700,
                               deadline=time.monotonic() + 180)
    except LLMError as error:
        if mode == "sound":
            if recipe:
                return {**recipe, "summary": "Модель не ответила. " + recipe["summary"]}
            raise ValueError("Модель не ответила. Для локальной настройки введи id=значение, "
                             "несколько ручек раздели точкой с запятой.") from error
        raise ValueError(f"Модель Элизы недоступна: {error}") from error
    finally:
        _BUSY.release()
    if not isinstance(result, dict) or not isinstance(result.get("summary"), str):
        raise ValueError("Элиза не вернула предложение в формате студии")
    values = result.get(key)
    if mode == "command":
        values = _command_result(values, tracks, inserts, mix_fields)
    elif mode == "producer":
        values = _producer_calls(values)
    elif mode == "midi":
        values = _midi_answer(values, ticks)
    elif mode == "arrange":
        assert isinstance(clips, list)
        if not isinstance(values, list) or not values:
            raise ValueError("Элиза вернула неверный список клипов")
        if any(not _range(i, 0, len(clips) - 1, True) for i in values) \
                or len(set(values)) != len(values):
            raise ValueError("Элиза вернула неверный список клипов")
    else:
        values = _validate_values(values, fields, exact=mode == "master")
        if mode == "master":
            values = {k: v / (100 if k in ("width", "glue") else 10) for k, v in values.items()}
    return {"summary": result["summary"].strip()[:320], key: values}
