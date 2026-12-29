"""Identify vocabulary tokens for writing systems outside the selected set."""

from __future__ import annotations

FOREIGN = (
    (0x2E80, 0x2FDF),
    (0x2FF0, 0x2FFF),
    (0x3000, 0x303F),
    (0x3040, 0x30FF),
    (0x3100, 0x31FF),
    (0x3200, 0x4DBF),
    (0x4E00, 0x9FFF),
    (0xA000, 0xA4CF),
    (0xAC00, 0xD7AF),
    (0xF900, 0xFAFF),
    (0xFE30, 0xFE4F),
    (0xFF00, 0xFFEF),
    (0x20000, 0x3FFFF),
)

def foreign_char(ch: str) -> bool:
    code = ord(ch)
    return any(lo <= code <= hi for lo, hi in FOREIGN)

def _byte_table() -> dict[str, int]:

    printable = (list(range(ord("!"), ord("~") + 1))
                 + list(range(ord("¡"), ord("¬") + 1))
                 + list(range(ord("®"), ord("ÿ") + 1)))
    codes = list(printable)
    extra = 0
    for b in range(256):
        if b not in printable:
            printable.append(b)
            codes.append(256 + extra)
            extra += 1
    return {chr(c): b for b, c in zip(printable, codes, strict=True)}

_BYTES = _byte_table()

def token_bytes(token: str, model: str) -> bytes | None:
    """Decode a token to bytes or return None if unsupported."""
    if model == "gpt2":
        try:
            return bytes(_BYTES[ch] for ch in token)
        except KeyError:
            return None

    if model in ("llama", "gemma", "gemma3", "gemma4") or (
            model and model not in ("gpt2",) and token.startswith("▁")):

        if len(token) == 6 and token.startswith("<0x") and token.endswith(">"):
            try:
                return bytes([int(token[3:5], 16)])
            except ValueError:
                return None
        return token.replace("▁", " ").encode("utf-8")
    return None

def _foreign_fragment(raw: bytes) -> bool:
    """Detect UTF-8 fragments that can only complete an excluded character."""
    for i, b in enumerate(raw):
        nxt = raw[i + 1] if i + 1 < len(raw) else None
        if 0xE3 <= b <= 0xED:
            return True
        if b == 0xE2 and nxt is not None and nxt >= 0xBA:
            return True
        if b == 0xEF and nxt is not None and (0xA4 <= nxt <= 0xAB
                                              or nxt in (0xBC, 0xBD)):
            return True
        if b == 0xF0 and nxt is not None and 0xA0 <= nxt <= 0xBF:
            return True
    return False

def foreign_tokens(tokens: list[str], types: list[int] | None,
                   model: str) -> list[int]:

    out: list[int] = []
    for i, token in enumerate(tokens):
        kind = types[i] if types and i < len(types) else 1
        if kind in (2, 3, 5):
            continue
        raw = token_bytes(token, model)
        if not raw:
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            if _foreign_fragment(raw):
                out.append(i)
            continue
        if any(foreign_char(ch) for ch in text):
            out.append(i)
    return out
