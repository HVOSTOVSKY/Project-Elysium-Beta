"""Create local timbre variations for A/B comparison in the studio."""

import re


def _color(attack, body, mid, high, mix):
    return {
        "fx_color_attack": attack,
        "fx_color_body": body,
        "fx_color_mid": mid,
        "fx_color_high": high,
        "fx_color_mix": mix,
    }

_RECIPES = (
    ("Панч", r"панч\w*|punch", _color(6, -1.8, 8, 3, 0.66)),
    ("Мягкая атака", r"мягк\w+ атак\w+|soft attack", _color(-9, 0.6, 5, 6, 0.7)),
    ("Сатурация", r"сатураци\w*|saturation", _color(0, 0.8, 16, 9, 0.54)),
    (
        "Плотная середина",
        r"плотн\w+ середин\w+|dense mids",
        _color(1.5, 1.8, 23, 0, 0.68),
    ),
    (
        "Воббл",
        r"воб+л\w*|wo+b+le",
        {
            "tt_throat": 0.93,
            "tt_sweep": 0.87,
            "tt_answer": 0.32,
            "tt_snap": 0.26,
            "tt_mouth_type": 4,
            "tt_mouth": 0.24,
            "tt_p_shape": 7,
            "tt_p_rate": 5,
            "tt_p_mouth": 0.64,
            "tt_p_fm": 0.29,
            "tt_fm": 0.15,
            "tt_rage": 0.4,
            "tt_p_vol": 0.17,
            "tt_tame": 0.24,
        },
    ),
    (
        "Гроул",
        r"гр[оа]ул\w*|growl\w*",
        {
            "tt_throat": 0.78,
            "tt_sweep": 0.85,
            "tt_answer": 0.73,
            "tt_snap": 0.54,
            "tt_mouth_type": 1,
            "tt_mouth": 0.33,
            "tt_p_shape": 8,
            "tt_p_rate": 3,
            "tt_p_mouth": 0.97,
            "tt_p_fm": 0.48,
            "tt_fm_src": 1,
            "tt_fm_ratio": 3,
            "tt_fm": 0.29,
            "tt_rage": 0.62,
            "tt_tame": 0.49,
        },
    ),
    (
        "Риддим",
        r"рид+им\w*|riddim",
        {
            "tt_throat": 0.88,
            "tt_sweep": 0.8,
            "tt_snap": 0.39,
            "tt_p_vol": 0.67,
            "tt_p_rate": 5,
            "tt_p_shape": 3,
            "tt_mouth_type": 2,
            "tt_mouth": 0.21,
            "tt_fm": 0.19,
            "tt_metal": 0.21,
        },
    ),
    (
        "Плак",
        r"пл[уа]к\w*|щип\w*|pluck\w*",
        {
            "e1_a": 0.003,
            "e1_d": 0.21,
            "e1_s": 0.045,
            "e1_r": 0.14,
            "f1_on": 1,
            "f1_cut": 2300,
            "f1_res": 0.24,
            "aua_aa": 0.004,
            "aua_ad": 0.24,
            "aua_as": 0.06,
            "aua_ar": 0.16,
            "aua_cut": 1600,
            "aua_env": 0.48,
            "ly_model": 0,
            "ly_attack": 0.002,
            "ly_decay": 0.62,
            "ly_damp": 0.58,
            "ly_bright": 0.69,
        },
    ),
    (
        "Воздушный пэд",
        r"п[эе]д\w*|pads?",
        {
            "e1_a": 0.46,
            "e1_d": 1.2,
            "e1_s": 0.74,
            "e1_r": 2.1,
            "a_uni": 4,
            "a_det": 0.15,
            "f1_cut": 4200,
            "aua_aa": 0.56,
            "aua_as": 0.82,
            "aua_ar": 2.3,
            "aua_drift": 0.28,
            "aua_spread": 0.73,
            "nx1_a": 0.32,
            "nx1_s": 0.74,
            "nx1_r": 1.4,
            "nx2_det": 7,
            "nx2_level": 0.28,
            "ly_attack": 0.48,
            "ly_release": 1.3,
            "ly_ens": 4,
            "ly_det": 8,
            "ly_width": 0.77,
        },
    ),
    (
        "FM-колокол",
        r"колокол\w*|bells?",
        {
            "nx1_a": 0.002,
            "nx1_d": 0.83,
            "nx1_s": 0.04,
            "nx1_r": 0.58,
            "nx2_ratio": 3.51,
            "nx2_level": 0.58,
            "nx2_d": 0.25,
            "nx2_s": 0.04,
            "nx_fb": 0.22,
        },
    ),
    (
        "Короткая бочка",
        r"бочк\w*|kicks?",
        {
            "kick_tune": 54,
            "kick_decay": 0.235,
            "kick_punch": 0.77,
            "kick_drive": 0.32,
            "kick_tone": 0.48,
        },
    ),
    (
        "Эйсид",
        r"[эеа]йсид\w*|acid|303",
        {
            "ox_cut": 315,
            "ox_res": 0.76,
            "ox_env": 0.68,
            "ox_decay": 0.19,
            "ox_drive": 0.52,
            "ox_accent": 0.82,
            "ox_slide": 0.085,
        },
    ),
    (
        "Чип-арпеджио",
        r"арп\w*|arp\w*|чиптюн\w*|chiptune",
        {
            "ir_bits": 7,
            "ir_arp": 3,
            "ir_tick": 2,
            "ir_duty_seq": 1,
            "ir_decay": 0.26,
            "ir_release": 0.07,
        },
    ),
    (
        "Камерный зал",
        r"камерн\w*|зал\w*|hall",
        {
            "or_hall": 0.24,
            "or_width": 0.71,
            "or_attack": 0.012,
            "or_release": 0.71,
            "or_bright": 10200,
        },
    ),
)

def suggest(rows, prompt):
    text = prompt.casefold()
    if "=" in text or re.search(
        r"\b(не|без|только|кроме|оставь|no|not|only|without)\b", text
    ):
        return None
    current = {key: (lo, hi, value) for key, _, lo, hi, value in rows}
    matches = []
    for title, pattern, recipe in _RECIPES:
        if not re.search(r"\b(?:" + pattern + r")\b", text):
            continue
        if "fx_color_mix" in recipe and not recipe.keys() <= current.keys():
            continue
        params = {}
        for key in recipe:
            if key not in current:
                continue
            lo, hi, value = current[key]
            new = recipe[key]
            if lo <= new <= hi and abs(value - new) > 1e-6:
                params[key] = new
        if len(params) >= 2:
            matches.append(
                {
                    "summary": f"Локально · {title}. Сравни с исходным звуком.",
                    "params": params,
                }
            )
    return matches[0] if len(matches) == 1 else None
