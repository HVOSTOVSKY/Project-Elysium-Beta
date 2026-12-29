"""Compose a public illustration from visible hero fields, without model calls."""

import re

from . import wear

PORTRAIT_SIZE = (832, 1472)
SCENE_SIZE = (1472, 832)
NEGATIVE = (
    "extra fingers, extra limbs, malformed hands, duplicate face, text, watermark"
)
FEATURES = {
    "глаза": "eyes",
    "волосы": "hair",
    "уши": "ears",
    "кожа": "skin",
    "рост": "height",
}
SIGNS = {
    "крылья": "wings",
    "рога": "horns",
    "хвост": "tail",
    "чешуя": "scales",
    "светящиеся глаза": "glowing eyes",
    "татуировка": "tattoo",
}
UNSEEN = re.compile(
    r"голос|запах|характер|привычк|возраст|вес\b|манер|пульс|мысл|секрет|память|"
    r"\b(?:voice|scent|smell|odor|personality|weight|age|habit|pulse|thoughts?|secrets?|memory)\b|"
    r"声|聲|嗓音|気配|匂い|气味|味道|性格|体重|年龄|年齢|習慣|习惯|記憶|记忆|秘密",
    re.I,
)
DISTINCTIVE = re.compile(
    r"протез|механич|шрам|кибер|имплант|крыл|рог|хвост|чешу|"
    r"prosthe|mechanical|scar\b|cyber|implant|wing|horn|tail\b|scale|"
    r"義手|義足|义肢|假肢|機械|机械|傷跡|疤|翼|角|尻尾|尾巴",
    re.I,
)


def clip(text, limit):
    """Keep whole words, with punctuation boundaries for unspaced text."""
    if len(text) <= limit:
        return text
    ends = [m.start() for m in re.finditer(r"[\s,.;!?、。！？；，]", text[: limit + 1])]
    return text[: ends[-1]].rstrip(" ,.;、，") if ends else ""


def describe(name, actor):
    details = [
        f"{key}: {value}"
        for key, value in actor.get("conditions", {}).items()
        if value and not UNSEEN.search(key)
    ]
    critical = [v for v in details if DISTINCTIVE.search(v)]
    traits = actor.get("features", {})
    cues = [
        name,
        actor.get("race"),
        actor.get("form"),
        *(SIGNS.get(k, k) for k in actor.get("signs", ())),
        *critical,
        *(f"{label}: {traits[k]}" for k, label in FEATURES.items() if traits.get(k)),
        actor.get("look"),
        actor.get("role"),
        *(
            f"{SIGNS.get(m['part'], m['part'])}: {m['value']}"
            for m in actor.get("marks", ())
        ),
        wear.brief(actor),
        *sorted(actor.get("gear", {}).values()),
        *(v for v in details if v not in critical),
    ]
    kept = []
    remaining = 850
    for cue in dict.fromkeys(filter(None, cues)):
        part = clip(cue.strip(), min(remaining, 300))
        if part:
            kept.append(part)
            remaining -= len(part) + 2
        if remaining <= 0:
            break
    return ", ".join(kept)


def frame(state, who, subject, direction=""):
    from .campaigns import public

    width, height = PORTRAIT_SIZE if who else SCENE_SIZE
    kind = (
        "Character portrait, full body, detailed face"
        if who
        else "Wide establishing shot, cinematic composition"
    )
    action = visible_action(state.get("narration", "")) if not who else ""
    cues = [
        "Illustrated storybook, fully clothed characters",
        kind,
        subject,
        action,
        direction,
        state.get("location"),
        state.get("era"),
        state.get("style"),
        state.get("tone"),
        sky(state),
        f"{state['hour'] % 24:02}:{state.get('minute', 0):02}",
    ]
    return {
        "prompt": public(", ".join(filter(None, cues))),
        "negative": NEGATIVE + (", extra person, crowd" if who else ""),
        "width": width,
        "height": height,
    }


NONVISUAL = re.compile(
    r"\b(?:feels?|thinks?|thought|remembers?|wonders?|knows?|hears?|heard|smells?|"
    r"sounds?|voices?|whispers?|said|says?|asks?|shouts?)\b|"
    r"слыш|дума[юе]|подума|помни|вспом|чувству|запах|пахн|говор|сказал|шепч|звук|голос|"
    r"聞こ|思[いうっ]|感じ|匂い|気持ち|話し|香り|考え|想起|思考|听见|听到|传来|觉得|气味|说道|声音",
    re.I,
)


def visible_action(narration):
    """Pick short scene cues from committed prose only, never from the player log."""
    clean = re.sub(r'«[^»]*»|「[^」]*」|“[^”]*”|"[^"]*"', " ", narration)
    cues = []
    for sentence in re.split(r"(?<=[.!?。！？])\s*|\n+", clean):
        sentence = sentence.strip()
        if not sentence or sentence.startswith(("—", "–", "-", "「")):
            continue
        if NONVISUAL.search(sentence) or not any(ch.isalnum() for ch in sentence):
            continue
        part = clip(sentence, 160)
        if part:
            cues.append(part)
    return " ".join(cues[-2:])


SKY = {
    "ясно и морозно": "clear frosty skies",
    "пасмурно, сыплет снег": "overcast, falling snow",
    "метель": "blizzard",
    "оттепель, под ногами слякоть": "thaw, slush underfoot",
    "серо и холодно": "grey cold skies",
    "солнечно, но прохладно": "cool sunshine",
    "моросит дождь": "drizzle",
    "ветрено": "windy",
    "тепло, всё в цвету": "warm, flowers in bloom",
    "туман с утра": "morning mist",
    "жарко и солнечно": "bright hot sunshine",
    "душно, к вечеру гроза": "humid, thunderclouds on the horizon",
    "тёплый ливень": "summer downpour",
    "ясно, лёгкий ветер": "clear skies, light breeze",
    "пасмурно и сыро": "damp and cloudy",
    "холодный дождь": "cold rain",
    "туман": "fog",
    "ясно и зябко, листопад": "clear and chilly, autumn leaves falling",
    "ветер рвёт листву": "windblown leaves",
}


def sky(state):
    from .campaigns import Party
    from .weather import weather_of

    value = state.get("simulation", {}).get("weather") or state.get("weather")
    if not value and "ledger" in state and "world" in state:
        party = Party(state)
        value = weather_of(party, party.day)
    return "weather: " + SKY.get(value, value) if value else ""


def nearby(state, near):
    subjects = []
    for name in near:
        npc = state["npcs"][name]
        details = npc.get("details", {})
        traits = [details.get("облик"), details.get("телосложение"), npc.get("pose")]
        subjects.append(", ".join([name, *(clip(v, 120) for v in traits if v)]))
    opponents = state.get("enemies", {})
    subjects.extend(
        name
        for name in state.get("initiative", ())
        if opponents.get(name, {}).get("hp", 0) > 0
    )
    return "; ".join(subjects[:6])
