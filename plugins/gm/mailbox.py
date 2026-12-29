"""Campaign communication medium, reachable locations and per-hero mailbox views."""

import re

from . import daily

DEVICE = re.compile(
    r"телефон|смартфон|айфон|мобильник|коммуникатор|пда\b|комлинк|"
    r"\b(?:cell[ -]?phone|smart[ -]?phone|holo[ -]?phone|iphone|phone|communicator|comlink|pda)\b|"
    r"手机|手機|通讯器|通信器|スマホ|スマートフォン|携帯電話|コミュニケーター",
    re.I,
)
POST = re.compile(
    r"почт|гонец|трактир|таверн|постоялый|замок|ратуш|гильди|городищ|поселени|деревн|пос[её]лок|"
    r"\b(?:post office|posthouse|postal|courier|messenger|inn|tavern|castle|guild|settlement|village|town hall)\b|"
    r"邮局|郵局|驿站|驛站|信使|城堡|酒馆|村庄|公会|郵便局|宿屋|酒場|ギルド|城下町|伝令",
    re.I,
)
CHANNELS = {
    "phone": ("📱", "сообщение"),
    "terminal": ("📡", "вызов"),
    "post": ("✉", "гонец"),
}
DEFAULTS = {"фэнтези": "post", "старина": "post", "будущее": "terminal"}


def medium(state, era):
    return state.get("mail_medium") or DEFAULTS.get(era, "phone")


def reachable(actor, method):
    if method == "post" or not actor.get("device_lost"):
        return True
    return any(
        count and DEVICE.search(item) for item, count in actor["bag"].items()
    ) or any(DEVICE.search(item) for item in actor.get("gear", {}).values())


def _post(place, locations):
    return POST.search(place + " " + locations.get(place, {}).get("about", ""))


def access(state, era):
    method = medium(state, era)
    if not daily.enabled(state, "correspondence"):
        return method, "disabled", "disabled", ""
    if state.get("awaiting_hero") or state.get("dead") or state["hp"] <= 0:
        return method, "unavailable", "unavailable", ""
    if not reachable(state, method):
        return method, "lost", "lost", ""
    if (
        state["custody"]
        or state.get("initiative")
        or state["ended"]
        or state.get("ward")
    ):
        return method, "unavailable", "", ""
    if method == "post":
        locations = state.get("map", {})
        if not _post(state["location"], locations):
            near = next(
                (
                    p
                    for p in dict.fromkeys([*state.get("places", []), *locations])
                    if _post(p, locations)
                ),
                "",
            )
            return method, "away" if near else "absent", "", near
    return method, "", "", ""


def view(state, era, lines):
    method, send, recv, place = access(state, era)
    icon, kind = CHANNELS[method]
    inbox = state.get("inbox", []) if not recv else []
    contacts = dict.fromkeys(
        [
            entry["от"]
            for entry in reversed(inbox)
            if "от" in entry and "кому" not in entry
        ]
        + [k for k, n in state["npcs"].items() if n.get("key")]
        + list(state["npcs"])
    )
    queue = state.get("outbox", {}) if not recv else {}

    def label(key):
        return (lines or {}).get("mail_" + key, key).format(place=place) if key else ""

    return {
        "screen": label(method),
        "icon": icon,
        "kind": kind,
        "medium": method,
        "selection": state.get("mail_medium", "auto"),
        "contacts": [
            key
            for key in contacts
            if key in state["npcs"]
            and not state["npcs"][key].get("dead")
            and "|" not in key
        ],
        "send_ok": not send,
        "recv_ok": not recv,
        "send_why": label(send),
        "recv_why": label(recv),
        "pending": {k: v["due"] for k, v in queue.items()},
        "waiting": sum(1 + len(e.get("following", [])) for e in queue.values()),
        "inbox": inbox[-40:],
    }
