"""Match prompt formatting to the target model."""
from __future__ import annotations

import re

STYLES = ("pony", "danbooru", "anima", "natural", "mixed", "unknown")

SCORE_RX = re.compile(r"\bscore_\d(?:_up)?\b", re.I)

PONY_RX = re.compile(r"\bscore_\d_up\b|\bscore_9\b", re.I)

DANBOORU_MARKERS = re.compile(
    r"\b(1girl|2girls|1boy|solo|masterpiece|best quality|absurdres|highres|"
    r"newest|year20\d\d|looking at viewer|full body|upper body|kemono)\b", re.I)
WEIGHT_RX = re.compile(r"\([^)]{1,40}:\s*\d+(\.\d+)?\s*\)")

def style_of(prompt: str) -> str:
    """Classify the style of one prompt."""
    text = str(prompt or "").strip()
    if len(text) < 12:
        return "unknown"
    if PONY_RX.search(text):
        return "pony"
    if SCORE_RX.search(text):
        return "anima"

    segments = [s.strip() for s in text.split(",") if s.strip()]
    if len(segments) >= 4:

        short = sum(1 for s in segments if len(s.split()) <= 4)
        share = short / len(segments)
        markers = bool(DANBOORU_MARKERS.search(text)) or bool(WEIGHT_RX.search(text))
        if share >= 0.75 and markers:
            return "danbooru"
        if share >= 0.9:
            return "danbooru"

    words = len(text.split())
    if words >= 12 and (text.count(".") >= 1 or len(segments) <= 3):
        return "natural"
    return "unknown"

def detect(prompts: list) -> tuple[str, str]:

    seen = [style_of(p) for p in prompts if p]
    seen = [s for s in seen if s != "unknown"]
    if not seen:
        return "unknown", "примеров с промптами нет"
    counts: dict[str, int] = {}
    for style in seen:
        counts[style] = counts.get(style, 0) + 1
    best, hits = max(counts.items(), key=lambda kv: kv[1])
    share = hits / len(seen)
    detail = ", ".join(f"{k}: {v}" for k, v in sorted(counts.items(),
                                                      key=lambda kv: -kv[1]))
    if share >= 0.7:
        return best, f"по {len(seen)} примерам ({detail})"
    return "mixed", f"примеры расходятся ({detail})"

HOWTO = {
    "pony": "Begin with score_9, score_8_up, score_7_up. Follow with short comma-separated "
            "Danbooru tags, such as 1girl, solo, long hair, forest.",
    "danbooru": "Order comma-separated tags from subject to details. Example 1girl, solo, "
                "silver hair, blue eyes, snow, forest, masterpiece. Weight a tag as (red scarf:1.2).",
    "anima": "Use comma-separated tags with a single score, such as masterpiece, best quality, "
             "score_7, 1girl, solo, fox ears, forest. Omit Pony score chains and _up suffixes.",
    "natural": "Write connected English prose describing the scene, light and viewpoint. "
               "Example: A red fox sits in a snowy pine forest at golden hour, seen from below.",
    "mixed": "The samples use both tags and prose. Start with prose unless the user asks for tags.",
    "unknown": "No reliable samples are available. Start with a natural English description.",
}

def build(style: str, description: str, triggers: list | None = None) -> str:

    body = " ".join(str(description or "").split())
    parts: list[str] = []
    if style == "pony":
        parts.append("score_9, score_8_up, score_7_up")
    parts.extend(str(t) for t in (triggers or []) if t)
    if body:
        parts.append(body)
    return ", ".join(p for p in parts if p)

SLOTS = ("subject", "look", "clothing", "action", "setting", "light",
         "camera", "style")

QUALITY = {
    "pony": "score_9, score_8_up, score_7_up",
    "danbooru": "masterpiece, best quality",
    "anima": "masterpiece, best quality, score_7",
}
TAG_STYLES = ("pony", "danbooru", "anima")
MAX_TAGS = 60

EXAMPLES = {
    "natural": (
        '{"subject": "a young woman", "look": "long wet dark hair, calm '
        'face", "clothing": "a damp wool coat", "action": "walking with a '
        'translucent umbrella", "setting": "a rain-slicked city street at '
        'dusk, neon shop signs mirrored in the asphalt", "light": "warm '
        'streetlight from behind, rim glow through the rain", "camera": '
        '"medium full shot at eye level", "style": "cinematic photo, muted '
        'teal and amber palette", "negative": "deformed hands, extra '
        'fingers, blurry, watermark"}'),
    "danbooru": (
        '{"subject": "1girl, solo", "look": "long hair, dark hair, wet '
        'hair", "clothing": "coat, holding umbrella, transparent umbrella", '
        '"action": "walking", "setting": "city street, night, rain, neon '
        'lights, reflection", "light": "backlighting, rim light", '
        '"camera": "full body, from side", "style": "anime coloring", '
        '"negative": "bad hands, extra digits, blurry, watermark"}'),
}
EXAMPLES["pony"] = EXAMPLES["danbooru"]
EXAMPLES["anima"] = EXAMPLES["danbooru"]
EXAMPLES["mixed"] = EXAMPLES["natural"]
EXAMPLES["unknown"] = EXAMPLES["natural"]

def effective_style(style: str, base: str = "", prompt: str = "") -> str:

    style = (style or "unknown").lower()

    base = str(base).strip()
    if base == "Krea 2":
        return "natural"
    if style in ("mixed", "unknown"):
        style = {"Pony": "pony", "Illustrious": "danbooru"}.get(base, style)
    if base in ("MOSS Image", "Anima") and prompt.strip():
        return "natural"
    if base == "Anima" and style in ("pony", "danbooru"):
        return "anima"
    return style if style in STYLES else "unknown"

def rules_for(style: str, base: str = "") -> str:
    """Use checkpoint examples to guide formatting within the encoder's capabilities."""
    base = str(base).strip()
    keep = ("Keep every requested subject, quantity, gender, color, pose, action, garment, "
            "spatial relationship and exclusion. Match each prop and attribute to its owner. "
            "Do not add characters, humanize animals or change the requested medium. "
            "Follow the requested style and selected LoRAs. Only fill gaps in lighting and viewpoint. ")
    if base == "Krea 2":
        return (keep + "Use a single natural English paragraph. Translate detailed scenes faithfully. "
                "Invent details only within the brief when explicitly asked to improvise. "
                "For a full view leave space around the whole group on all four sides, including "
                "above heads and below shoes. Preserve deliberate close-ups and crops. "
                "Omit quality tags, scores, filenames and settings. At CFG 1 the negative prompt "
                "has no effect. Express constraints visually in the positive description. "
                "For no bystanders show clear space around the subjects in the requested setting. "
                "Keep crowds if requested.")
    if base == "Anima":
        return (keep + "Translate the whole scene into at least two coherent English sentences. "
                "Omit commands, format instructions and invented details. The app adds quality scores "
                "from this checkpoint's examples. Never append Pony _up tags. Only use an @artist "
                "reference when the user names that artist.")
    if base == "MOSS Image":
        form = ("Use short tags with leading quality labels." if style in TAG_STYLES else
                "Write connected English prose without quality scores.")
        return (keep + form + " Preserve connections between objects. A LoRA never overrides the "
                "subject. Omit the literal words 'danbooru tags' and Pony score chains.")
    return keep + HOWTO.get(style, HOWTO["unknown"])

def caption_quality(style: str, base: str, sample: str = "") -> str:
    """Extract leading quality scores without copying the sample scene."""
    if base == "Anima":

        quality: list[str] = []
        for tag in sample.lower().split(","):
            tag = tag.strip()
            if (tag not in {"masterpiece", "best quality", "highres", "hires", "absurdres"}
                    and not re.fullmatch(r"score_[1-9]", tag)):
                break
            if tag not in quality:
                quality.append(tag)
        return ", ".join(quality) or QUALITY.get(style, "")
    return QUALITY.get(style, "") if base == "MOSS Image" else ""

def add_triggers(prompt: str, triggers: list[str]) -> str:
    """Insert LoRA triggers after any required score prefix."""
    missing = [t for t in dict.fromkeys(triggers) if t.lower() not in prompt.lower()]
    if not missing:
        return prompt
    prefix = re.match(r"(?i)(?:(?:masterpiece|best quality|highres|hires|absurdres|"
                      r"score_\d(?:_up)?)(?:\s*,\s*|$))+", prompt)
    if not prefix:
        return ", ".join([*missing, prompt])

    head, tail = prefix.group().rstrip(" ,"), prompt[prefix.end():]
    return ", ".join([head, *missing, *([tail] if tail else [])])

_JSON_OBJECT = re.compile(r"\{.*\}", re.S)

def parse_slots(raw: str) -> dict[str, str]:

    import json

    text = str(raw or "")
    match = _JSON_OBJECT.search(text)
    if match:
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            data = None
        if isinstance(data, dict):
            out: dict[str, str] = {}
            for key, value in data.items():
                if isinstance(value, list):
                    value = ", ".join(str(v) for v in value if v)
                if isinstance(value, str) and value.strip():
                    out[str(key).lower()] = " ".join(value.split())
            if any(k in out for k in SLOTS):
                return out
    legacy: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        upper = stripped.upper()
        if upper.startswith("PROMPT:"):
            legacy["prompt"] = stripped[7:].strip()
        elif upper.startswith("NEGATIVE:"):
            legacy["negative"] = stripped[9:].strip()
    return legacy if legacy.get("prompt") else {}

_ARTICLE = re.compile(r"^(a|an|the)\s+", re.I)

def to_tags(text: str) -> list[str]:

    out: list[str] = []
    pieces: list[str] = []
    for piece in re.split(r"[,;.]|\s+and\s+", str(text or "")):

        if len(piece.split()) > 5 and '"' not in piece:
            pieces += re.split(r"\s+(?:with|made of|of|through|in|on|at|"
                               r"from|while|against)\s+", piece)
        else:
            pieces.append(piece)
    for piece in pieces:
        tag = _ARTICLE.sub("", piece.strip())
        tag = re.sub(r"^(wearing|with|she is|he is|they are)\s+", "", tag,
                     flags=re.I).strip()
        if tag:
            out.append(tag.lower() if not re.search(r"\"", tag) else tag)
    return out

def _dedupe(tags: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for tag in tags:
        key = tag.lower().strip()
        if key and key not in seen:
            seen.add(key)
            out.append(tag)
    return out

def panel_prompt(text: str, entry) -> str:
    """Prepare a panel without another LLM call in the rendering queue."""
    if not entry:
        return text
    base = entry.base
    style = effective_style(getattr(entry, "prompt_style", ""), base, text)
    if style in TAG_STYLES:
        tags = _dedupe(to_tags(text))
        prefix = QUALITY[style].split(", ")
        content = [t for t in tags if t not in prefix and not SCORE_RX.fullmatch(t)]
        return ", ".join([*prefix, *content])
    if base == "Anima":
        quality = caption_quality(style, base, getattr(entry, "prompt_sample", ""))
        if quality and not text.lower().startswith(quality.lower()):
            return f"{quality}, {text}"
    return text


def useful_slots(slots: dict[str, str], source: str) -> bool:
    """Reject empty, technical-only and severely truncated model answers."""
    from .comics.planning import camera_only

    scene = " ".join(slots.get(k, "") for k in ("subject", "prompt", "action", "setting")).strip()
    if not scene or camera_only(scene):
        return False
    return len(scene.split()) >= 3 or len(source.split()) < 12


def lettering_instruction(texts: list[str], sign: bool = False) -> str:
    """Tell the model where to place lettering and let code restore the exact text."""

    carrier = ("Use {{SIGN}} for the requested signboard and {{SIGN}}s for the plural. "
               "Keep separate tablets and cards as requested. " if sign else "")
    if not texts:
        return carrier + "Leave lettering out of the scene unless explicitly requested. "
    markers = ", ".join(f"{{{{TEXT_{i}}}}}" for i in range(1, len(texts)+1))
    return (carrier + "In subject, put each unquoted lettering marker on its corresponding object "
            "in the order given by the user. The app restores the exact characters. "
            "Use each marker once. Markers: " + markers + ". ")

_LETTERING_MARKER = re.compile(r'["«“„「『]?\{\{TEXT_(\d+)\}\}["»”“」』]?')
_SIGN_MARKER = re.compile(r'["«“„「『]?\{\{SIGN\}\}["»”“」』]?')

def restore_lettering(prompt: str, texts: list[str], sign: bool = False) -> str:
    """Expand valid markers and reject unresolved control tokens."""
    if ("{{SIGN" in _SIGN_MARKER.sub("", prompt)
            or (_SIGN_MARKER.search(prompt) and not sign)):
        return ""
    prompt = _SIGN_MARKER.sub("signboard", prompt)
    matches = list(_LETTERING_MARKER.finditer(prompt))
    if ("{{TEXT_" in _LETTERING_MARKER.sub("", prompt)
            or any(not 1 <= int(m.group(1)) <= len(texts) for m in matches)):
        return ""
    return _LETTERING_MARKER.sub(
        lambda m: f'"{texts[int(m.group(1)) - 1]}"', prompt)

def text_clause(style: str, texts: list[str], sign: bool) -> str:
    """Preserve the user's requested lettering verbatim."""
    if not texts:
        return ""
    quoted = ", ".join(f'"{t}"' for t in texts)
    if style in TAG_STYLES:
        return ("holding sign, " if sign else "") + f"text {quoted}"
    where = "a sign that reads" if sign else "the text"
    return f"{where} {quoted}"

def assemble(style: str, slots: dict[str, str], texts: list[str] | None = None,
             sign: bool = False) -> str:
    """Assemble the prompt fields in the target model's format."""
    style = style if style in STYLES else "unknown"
    if "prompt" in slots and not any(k in slots for k in SLOTS):
        return slots["prompt"]
    words = {k: slots.get(k, "").strip() for k in SLOTS}
    clause = text_clause(style, list(texts or []), sign)
    if style in TAG_STYLES:
        tags: list[str] = []
        for key in SLOTS:
            tags += to_tags(words[key])
        if clause:
            tags += [t.strip() for t in clause.split(", ") if t.strip()]
        tags = _dedupe(tags)[:MAX_TAGS]
        return ", ".join([QUALITY[style], *tags])

    head = ", ".join(w for w in (words["subject"], words["look"]) if w)
    if words["clothing"]:
        wear = words["clothing"]
        head += ("" if not head else ", ") + (
            wear if wear.lower().startswith(("wearing", "in ", "dressed"))
            else f"wearing {wear}")
    if words["action"]:
        head += ("" if not head else ", ") + words["action"]
    if clause:
        head += ("" if not head else ", ") + clause
    sentences = [head]
    if words["setting"]:
        sentences.append(words["setting"])
    sentences += [w for w in (words["light"], words["camera"], words["style"])
                  if w]
    text = ". ".join(s.strip().rstrip(".") for s in sentences if s.strip())
    return (text[:1].upper() + text[1:] + ".") if text else ""

_KIDDISH = (
    (re.compile(r"\b(?:miniature|tiny|little|small)\s+(?:doll[- ](?:faced|like)\s+)?"
                r"(?:girl|woman|lady)\b", re.I), "petite young woman"),
    (re.compile(r"\bdoll[- ](?:faced|like)\s+(?:girl|woman)\b", re.I),
     "young woman with a doll-like face"),
    (re.compile(r"(?<![\d-])\bgirl\b", re.I), "young woman"),
    (re.compile(r"\bgirlish\b", re.I), "youthful"),
    (re.compile(r"\b(?:miniature|tiny)\b", re.I), "petite"),
)
ADULT_NOTE = "Everyone in the image is an adult."
CHILD_NEGATIVE = ("child, kid, toddler, baby, infant, little girl, little boy, "
                  "loli, shota, minor, childlike, underage")

def adult_frame(prompt: str, negative: str) -> tuple[str, str]:
    """Apply age restrictions to explicit requests."""
    for rx, word in _KIDDISH:
        prompt = rx.sub(word, prompt)
    if ADULT_NOTE.lower() not in prompt.lower():
        prompt = f"{prompt.rstrip(' .')}. {ADULT_NOTE}"
    have = {x.strip().lower() for x in (negative or "").split(",")}
    extra = [x for x in CHILD_NEGATIVE.split(", ") if x not in have]
    if extra:
        negative = ", ".join(x for x in [negative.strip(" ,") if negative else "", *extra] if x)
    return prompt, negative

_CHILD_ROOM = re.compile(
    r"(?<![a-z])(?:children|kids?|child)(?:['’]s)?\s+"
    r"(room|bedroom|playroom|nursery)(?![a-z])", re.I)
_CHILD_TAG = re.compile(
    r"(?<![a-z])(?:children|kids?|child)(?:['’]s)?"
    r"(?=\s*[-–]?\s*(?:(?:like|ish|themed|styled?|sized|size)\s+"
    r"(?:(?:pink|blue|white|pastel|frilly|ruffled)\s+){0,2})?"
    r"(?:clothes?|dress|outfit|costume|wardrobe|furniture|toys?|bed\b|crib|"
    r"bottle|pacifier|blanket|bib|onesie|romper|diapers?|decor\w*|"
    r"items|things|cut|print|pattern))", re.I)
_CHILD_SIMILE = re.compile(
    r"(?<![a-z])(dressed\s+like)\s+(?:a|an|the)\s+(?:child|kid)s?(?![a-z])", re.I)

def adult_party_prompt(prompt: str) -> str:

    text = _CHILD_ROOM.sub(
        lambda m: "nursery", prompt or "")
    text = _CHILD_TAG.sub("baby", text)
    return _CHILD_SIMILE.sub(lambda m: f"{m.group(1)} an adult baby", text)

