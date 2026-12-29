"""Recognize rooms on a shared map without merging separately named buildings."""

import re
import unicodedata
from functools import lru_cache

_BUILDINGS = (
    (r"зам(?:ок|к[аеу]|ком)|castle", "城堡|お城|城郭"),
    (r"двор(?:ец|ц[аеу]|цом)|palace", "宮殿|宫殿"),
    (r"особняк(?:[аеу]|ом)?|mansion", "屋敷|宅邸"),
    (r"поместь[еяюи]|усадьб[аеуы]|manor|estate", "庄园|荘園"),
    (r"крепост[ьи]|fortress", "要塞"),
    (r"башн[яеию]|tower", "高塔|塔"),
    (r"монастыр[ьяею]|monastery", "修道院"),
    (r"академи[яию]|academy", "学院|学園"),
    (r"гильди[яию]|guild", "ギルド|公会"),
    (r"таверн[аыеу]|tavern", "酒場|酒馆"),
    (r"трактир(?:[аеу]|ом)?|inn", "旅館|客栈"),
)
_SITE = re.compile(
    "|".join(rf"(\b(?:{words})\b|{ideographs})" for words, ideographs in _BUILDINGS)
)
_SIGN = re.compile(r'[«“「『"]([^»”」』"]+)[»”」』"]')
_ROOM = re.compile(
    r"\b(?:кухн[яеию]|покои(?: хозяина)?|комнат[аыеу]|зал[аеу]?|спальн[яеию]|коридор|в|во|из|при|"
    r"kitchen|hall|bedroom|room|corridor|the|in|of|at)\b|[の的]?(?:厨房|台所|部屋|房间|大厅|廊下|走廊)"
)


@lru_cache(maxsize=1024)
def _parse(label):
    root = " ".join(
        unicodedata.normalize("NFKC", label).casefold().replace("ё", "е").split()
    ).partition(" / ")[0]
    match = _SITE.search(root)
    if not match:
        return root, None, ""
    sign = _SIGN.search(root)
    rest = root[: match.start()] + " " + root[match.end() :]
    name = (
        sign[1].strip()
        if sign
        else " ".join(_ROOM.sub(" ", rest).split()).strip(" -–—:")
    )
    return root, match.lastindex, name


def same_site(here, site):
    if not here or not site:
        return False
    a, kind, name = _parse(here)
    b, other, title = _parse(site)
    if a == b:
        return bool(a)
    return (
        kind is not None and kind == other and (not name or not title or name == title)
    )
