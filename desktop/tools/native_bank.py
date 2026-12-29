"""Check Forge tables and export legacy Faust recipes separately."""

import argparse
import json
import re
import tempfile
from pathlib import Path

from native_bank_drums import UDAR
from native_bank_special import ANSAMBL, KISLOTA, PIXEL, RAZLOM
from native_bank_tonal import NYX, SIRIN, SYLPH

ROOT = Path(__file__).resolve().parents[2]
SOURCES = (ROOT / "modules/studio/music", ROOT / "plugins/music/instruments")
FORGE = Path(__file__).resolve().parents[1] / "app/src/daw/forge/flux"
BANKS = {"sirin": SIRIN, "sylph": SYLPH, "nyx": NYX, "pixel": PIXEL,
         "razlom": RAZLOM, "kislota": KISLOTA, "ansambl": ANSAMBL, "udar": UDAR}

# The desktop may ship ely.lib in both trees. Read a complete set from one tree.
INSTRUMENTS = next(
    (path for path in SOURCES
     if (path / "ely.lib").is_file() and all((path / f"{name}.dsp").is_file() for name in BANKS)),
    SOURCES[0],
)

VOICINGS = {
    "sirin": (("Ядро", 1, 1, 1, 0), ("Дымка", .55, 1.39, .68, 0),
              ("Искра", 1.55, .72, 1.26, 0), ("Траектория", .83, 1.12, 1.67, .075)),
    "sylph": (("Ядро", 1, 1, 1, 0), ("Бархат", .57, 1.45, .60, 0),
              ("Пробивной", 1.55, .71, .72, 0), ("Широкий", 1.11, 1.19, 1.48, .055)),
    "nyx": (("Ядро", 1, 1, 1, 0), ("Дерево", .60, 1.46, .57, 0),
            ("Стекло", 1.48, .77, 1.40, 0), ("Двойной резонанс", 1.07, 1.16, .87, .06)),
    "pixel": (("Ядро", 1, 1, 1, 0), ("Картридж", .69, .73, .62, 0),
              ("Аркада", 1.26, 1.14, 1.26, 0), ("Демо-сцена", .85, 1.34, 1.55, .045)),
    "razlom": (("Ядро", 1, 1, 1, 0), ("Гранит", .70, .74, .68, 0),
               ("Абразив", 1.47, .91, 1.28, 0), ("Излом", 1.14, 1.27, 1.55, 0)),
    "kislota": (("Ядро", 1, 1, 1, 0), ("Низкий контур", .61, 1.31, .77, 0),
                ("Вскрытие", 1.52, .72, 1.24, 0), ("Насыщение", 1.07, 1.13, 1.04, .045)),
    "ansambl": (("Ядро", 1, 1, 1, 0), ("Сурдина", .61, .89, .61, 0),
                ("Яркая секция", 1.56, .74, 1.17, 0), ("За сценой", .84, 1.31, 1.31, .065)),
    "udar": (("Ядро", 1, 1, 1, 0), ("Плотный", .81, .69, .63, 0),
             ("Острый", 1.22, .88, 1.27, 0), ("Воздушный", 1.03, 1.48, .83, .075)),
}

AXES = {
    "sirin": ("f_cut n_color", "e1_d e1_r e2_d", "l_pos l2_b l2_warp f_env a_det"),
    "sylph": ("fa_c fb_c", "a_d a_r m1_d", "o1_det o2_det l1_cut l1_pw m1_cut drift"),
    "nyx": ("cut", "env_d env_r a_dec b_dec", "a_idx b_idx cross a_fb"),
    "pixel": ("hold_hz noise_t", "env_d env_r slide_t", "pwm vib p2_lvl noise"),
    "razlom": ("cut f1 f2", "env_d env_r drop_t", "fm_lfo morph_lfo form_lfo fold drive a_pm"),
    "kislota": ("cut", "dec glide", "env accent"),
    "ansambl": ("cut", "atk rel", "chorus det vib"),
    "udar": ("h_tone k_tune s_tune t_tune", "k_dec k_pdec s_dec s_snap c_dec h_cdec h_odec t_dec y_dec p_dec",
             "k_click k_drive s_wire x_dist"),
}
CONTROL = re.compile(r'(?:hslider|vslider|nentry)\("([^"\[]+)[^"]*",\s*([^,]+),\s*([^,]+),\s*([^,]+),')


def controls(device):
    source = (INSTRUMENTS / f"{device}.dsp").read_text("utf-8")
    source += (INSTRUMENTS / "ely.lib").read_text("utf-8")
    return {key: (float(lo), float(hi)) for key, _, lo, hi in CONTROL.findall(source)}


def make_presets(device):
    ranges = controls(device)
    for group, recipes in BANKS[device].items():
        for sonic_name, recipe in recipes.items():
            for version, color, time, motion, delay in VOICINGS[device]:
                patch = dict(recipe)
                for keys, factor in zip(AXES[device], (color, time, motion), strict=True):
                    for key in patch.keys() & set(keys.split()):
                        patch[key] *= factor
                if delay:
                    patch.update(x_dl=max(delay, patch.get("x_dl", 0)), x_dlt=patch.get("x_dlt", 93),
                                 x_dlf=patch.get("x_dlf", .19))
                if device == "kislota" and version == "Насыщение":
                    patch["drive"] = min(1, patch["drive"] + .26)
                if device == "pixel" and version == "Демо-сцена":
                    patch["stereo"] = min(1, patch["stereo"] + .22)
                for key, value in patch.items():
                    lo, hi = ranges[key]
                    if not lo <= recipe.get(key, value) <= hi:
                        raise ValueError(f"{device} {sonic_name}: {key} вне диапазона {lo}..{hi}")
                    patch[key] = round(min(hi, max(lo, value)), 5)
                yield f"{group} · {sonic_name} / {version}", patch


def _unique(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("повтор ключа")
    return result


def check_table(path: Path) -> int:
    names: set[str] = set()
    with path.open(encoding="utf-8") as stream:
        for number, row in enumerate(stream, 1):
            try:
                name, data = row.split("\t", 1)
                if not name.strip() or name.casefold() in names:
                    raise ValueError("пустое или повторное имя")
                names.add(name.casefold())
                params = json.loads(data, object_pairs_hook=_unique)
                if not isinstance(params, dict) or not params:
                    raise ValueError("нет параметров")
                for key, value in params.items():
                    if not key.strip() or type(value) not in (int, float) or not abs(value) <= 3.4028234663852886e38:
                        raise ValueError(f"недопустимый параметр {key}")
            except ValueError as error:
                raise ValueError(f"{path.name}, строка {number} — {error}") from error
    if not names:
        raise ValueError(f"{path.name} пуст")
    return len(names)


def check_forge(folder: Path) -> dict[str, int]:
    return {key: check_table(folder / f"{key}.tsv") for key in (*BANKS, "orfey")}


def sync_presets(banks: dict, destination: Path) -> None:
    folder = destination.expanduser().resolve()
    if any(folder.is_relative_to(source.resolve()) for source in (*SOURCES, FORGE)):
        raise ValueError("Выбери отдельный каталог для экспорта Faust")
    folder.mkdir(parents=True, exist_ok=True)
    for device, new in banks.items():
        if device not in BANKS:
            raise ValueError(f"Нет инструмента {device}")
        path = folder / f"{device}.presets.json"
        previous = json.loads(path.read_text("utf-8"), object_pairs_hook=_unique) if path.exists() else {}
        if not isinstance(previous, dict):
            raise ValueError(f"Неверный формат {path.name}")
        combined = previous | new
        if previous == combined:
            continue
        raw = json.dumps(combined, ensure_ascii=False, allow_nan=False, indent=2)
        with tempfile.NamedTemporaryFile(dir=folder, delete=False, mode="w", encoding="utf-8") as temp:
            staged = Path(temp.name)
            try:
                temp.write(raw + "\n")
                temp.close()
                staged.replace(path)
            finally:
                staged.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export-faust", type=Path, metavar="DIR", help="экспорт старых рецептов в отдельную папку")
    args = parser.parse_args()
    try:
        counts = check_forge(FORGE)
        print(f"Forge · {len(counts)} таблиц · {sum(counts.values())} строк")
        if args.export_faust:
            banks = {device: dict(make_presets(device)) for device in BANKS}
            sync_presets(banks, args.export_faust)
            print(f"Faust · экспортировано {sum(map(len, banks.values()))} пресетов")
    except (OSError, ValueError) as error:
        parser.error(str(error))
