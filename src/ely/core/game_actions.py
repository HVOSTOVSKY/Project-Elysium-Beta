"""Game actions shared by clients and engines. No storage or plugin imports."""

from collections.abc import Collection, Iterable

TRANSFER = ("pack", "store")
OUTFITS = ("seed", "save", "wear", "delete")


def wardrobe_operations(
    *, outfits: bool = True, extensions: Iterable[str] = ()
) -> tuple[str, ...]:
    """Each engine supplies only its installed operations, never client input."""
    base = TRANSFER + OUTFITS if outfits else TRANSFER
    return tuple(dict.fromkeys((*base, *extensions)))


def wardrobe_request(
    op: object, value: object, allowed: Collection[str]
) -> tuple[str, str]:
    if not isinstance(op, str) or op not in allowed:
        raise ValueError("Unknown wardrobe action")
    if op == "seed":
        return op, ""
    limit = 80 if op in TRANSFER else 40
    if not isinstance(value, str) or not value.isprintable() or len(value) > limit:
        raise ValueError("Invalid wardrobe selection")
    value = value.strip()
    if not value:
        raise ValueError("Empty wardrobe selection")
    return op, value


def outfit_title_taken(title: str, names: Iterable[str]) -> bool:
    """Preserve the original display spelling. Never replace a named outfit implicitly."""
    folded = title.casefold()
    return any(name.casefold() == folded for name in names)


def hero_target(
    requested: object, names: Iterable[str], *, error: str = "unknown hero"
) -> str:
    """Only an empty string means default. Never guess a stale or ambiguous target."""
    if not isinstance(requested, str):
        raise ValueError(error)
    if not requested:
        return ""
    if not requested.strip() or sum(name == requested for name in names) != 1:
        raise ValueError(error)
    return requested
