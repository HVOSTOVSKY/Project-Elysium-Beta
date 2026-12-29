"""Describe Eliza's distinctive features from her concept sheets and stickers."""

import re

FACE = (
    "young adult woman, soft peach cheeks and a tapered chin",
    "almond-shaped violet eyes with tiny gold diamond pupils and winged upper lashes",
    "lavender chin-length asymmetric bob with a dark plum underlayer, side-swept bangs and a longer lock on her right",
    "one small high bun at the back, a slim diagonal braid along her left temple (viewer-right in front view)",
    "one white six-petal asphodel hair clip with a golden center beside the braid",
)
SUIT = (
    "cropped lilac blazer with broad pointed dark plum lapels and matching angular cuffs with gold diamonds",
    "white shirt front, dark collar, wine-red ribbon bow pinned with a gold diamond brooch",
)
SKIRT = (
    "high pointed waistband with two gold buttons, knee-length pleated deep plum skirt",
    "opaque plum tights and dark lace-up platform shoes",
)
BACK = ("one long raspberry bookmark ribbon with a gold diamond tip hanging from the back waist",)
STYLE = (
    "hand-drawn anime illustration with variable-width dark plum outlines",
    "bold flat shapes, crisp cel shadows, fine printed paper grain",
    "warm amber rim light against cool indigo shadows, restrained raspberry and gold accents",
)
LOOK = ", ".join(FACE + SUIT + SKIRT + STYLE)

_SELF = re.compile(
    r"\b(?:(?:авто)?портрет(?:а|е|ом|ы)?\s+элизы|твой автопортрет|селфи элизы|"
    r"(?:нарисуй|изобрази|покажи|сгенерируй|рисую|изображаю|нарисуешь|нарисовать)"
    r"(?:,? пожалуйста,?)? (?:сам[ау] )?(?:себя|элизу|свой автопортрет)|"
    r"я,? элиза|eliza(?:'s)? self[- ]portrait|(?:self[- ]?)?portrait of eliza|draw (?:yourself|eliza))\b",
    re.I,
)
_SUBJECT = re.compile(r"^(?:элиза|eliza)(?:$|\s+(?!(?:нарисуй|изобрази|покажи|draw)\b))", re.I)
_SKIP = re.compile(
    r"\b(?:не (?:саму )?(?:себя|элизу|автопортрет|рисуй (?:себя|элизу))|без элизы|"
    r"not (?:yourself|eliza)|элиз[аыу] дулиттл|eliza doolittle)\b", re.I,
)
_OTHER_STYLE = re.compile(
    r"\b(?:в (?:другом )?стиле|акварел\w*|реалист\w*|фотореал\w*|фотографи\w*|"
    r"маслом|пиксельн\w*|угл[её]м|карандаш\w*|3[dд]|watercolou?r|oil painting|"
    r"photoreal\w*|realistic|pixel art|pencil|in the style of)\b", re.I,
)
_CHANGE = re.compile(
    r"\b(?:переоде\w*|костюм\w*|свитер\w*|футболк\w*|плать\w*|куртк\w*|"
    r"пальто|худи|пижам\w*|халат\w*|купальник\w*|без (?:одежды|жакета)|"
    r"нов\w+ одежд\w*|друг\w+ одежд\w*|wearing|outfit|sweater|dress|hoodie)\b",
    re.I,
)


_SELF_CJK = re.compile(
    r"(?:あなた|自分|エリザ)の(?:姿|自画像|顔)(?:を)?(?:描|かい)|"
    r"エリザの自画像|"
    r"画(?:一[张幅])?(?:你自己|你的?自画像|你的样子)|伊丽莎的自画像"
)
_CHANGE_CJK = re.compile(
    r"着替え|衣装|セーター|シャツ|パーカー|ワンピース|コート|パジャマ|"
    r"换装|穿着|换上|衣服|毛衣|衬衫|连衣裙|外套|睡衣"
)
_EXCLUDE = re.compile(
    r"\bне (?:себя|элизу|рисуй себя|автопортрет)\b|"
    r"\b(?:not |never |don['’]t )(?:draw )?(?:yourself|eliza|a self[- ]portrait)\b|"
    r"(?:自分|あなた|エリザ)(?:ではなく|じゃなく)|"
    r"(?:不要画|别画|不是)(?:你自己|你的自画像|伊丽莎)", re.I,
)



def drawing_request(asked: str) -> str:
    """Ignore the example self-portrait in an internal drawing invitation."""
    return "" if asked.lstrip().startswith(("[Служебно: Share a drawing.", "[Служебно: ты сама решила")) else asked


def details(description: str, asked: str) -> tuple[str, ...]:
    text = f"{drawing_request(asked)}\n{description}"
    if _EXCLUDE.search(text) or _SKIP.search(text) or re.search(
        r"不要画伊丽莎|エリザを描かない|エリザ以外|伊丽莎以外", text
    ):
        return ()
    if not (_SELF.search(text) or _SELF_CJK.search(text) or _SUBJECT.match(description.strip())):
        return ()
    if _CHANGE.search(text) or _CHANGE_CJK.search(text):
        return FACE
    outfit: tuple[str, ...] = SUIT
    if re.search(r"в полный рост|full[- ]body|с ног до головы|全身", text, re.I):
        outfit += SKIRT
    if re.search(r"со спины|спиной к|вид сзади|from behind|back view|後ろ姿|背中|背影|背面", text, re.I):
        outfit += BACK
    return FACE + outfit


def traits(description: str, asked: str) -> tuple[str, ...]:
    identity = details(description, asked)
    text = f"{drawing_request(asked)}\n{description}"
    if not identity or _OTHER_STYLE.search(text) or re.search(
        r"水彩|素描|铅笔|鉛筆|油絵|油画|写实|写実|ピクセル|像素|風に|风格|画风|画風|3D", text, re.I
    ):
        return identity
    return identity + STYLE


def restore(prompt: str, traits: tuple[str, ...], *, tagged: bool = False) -> str:
    """Restore omitted features after translation without repeating the whole description."""
    if not traits or not prompt.strip():
        return prompt
    anchors = (
        ("violet", "gold diamond"), ("asymmetric bob", "lavender"), ("braid", "bun"),
        ("asphodel", "golden center"), ("lapels",), ("bow", "brooch"), ("pleated",),
        ("lace-up",), ("bookmark",), ("plum outlines",), ("paper grain",), ("rim light", "indigo"),
    )
    low = prompt.lower()
    missing = [phrase for phrase, keys in zip(FACE[1:] + SUIT + SKIRT + BACK + STYLE, anchors, strict=True)
               if phrase in traits and not all(key in low for key in keys)]
    if not missing:
        return prompt
    if tagged:
        return ", ".join([prompt, *missing])
    return prompt.rstrip(" .,") + ". Eliza is depicted with " + ", ".join(missing) + "."
