"""Personal feeds, guest appearances and the common in-game clock."""

import json
import zlib

import pytest
from test_campaign_broadcast import choose, start
from test_campaign_employment import act, opened, view


def send(gm, kind, caption, hero="Iris"):
    state = view(gm, hero)
    assert state.get("social", {}).get("offers", {}).get(kind)
    return act(gm, state["social"]["offers"][kind]["command"] + "|" + caption, hero)


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_first_post_uses_the_current_hero_and_survives_restart(tmp_path, lang):
    with opened(tmp_path, lang) as gm:
        start(gm)
        caption = "Pier at sunrise"
        state = send(gm, "post", caption, "Kai")
        s = gm._read("bay")
        day = s["hour"] // 24 + 1
        seed = f"{s.get('seed', s['world'])}|{day}|{caption}"
        likes = int(27 * ((zlib.crc32(seed.encode()) % 60) / 100 + 0.7))
        if zlib.crc32(("вирус|" + seed).encode()) % 1000 < 45:
            likes *= 5 + zlib.crc32(caption.encode()) % 8
        channel = state["channel"]
        assert channel["posts"][-1]["likes"] == likes
        assert channel["followers"] == 150 + likes // 8
        assert not view(gm).get("channel")
        assert caption in state["social"]["feed"][0]
        assert (
            json.loads(gm.gm_story("bay"))["simulation"]["social"]["latest"]["caption"]
            == caption
        )
    with opened(tmp_path, lang) as gm:
        assert view(gm, "Kai")["channel"] == channel
        gm.rewind("bay", state["revision"])
        assert not view(gm, "Kai").get("channel")


@pytest.mark.parametrize("days", [0, 1, 2])
def test_announcement_applies_once_to_the_next_stream(tmp_path, days):
    from plugins.gm import broadcast
    from plugins.gm.campaigns import Party

    with opened(tmp_path) as gm:
        start(gm)
        sent = send(gm, "announce", "Concert at dusk")
        likes = sent["channel"]["posts"][0]["likes"]
        for _ in range(days * 3):
            act(gm, "wait 480m")
        s = gm._read("bay")
        ch = dict(s["channel"])
        ch.pop("announcement")
        _, base = broadcast.audience(Party(s), s, ch)
        first = choose(gm, "start")["channel"]
        assert first["live"]["fresh"] == base + (2 * (likes // 4) if days < 2 else 0)
        assert "announcement" not in first
        act(gm, "wait 10m")
        closed = choose(gm, "end")
        assert closed["channel"]["posts"][-1]["kind"] == "stream"
        assert closed["channel"]["posts"][-1]["online"] == first["live"]["online"]
        assert (
            closed["channel"]["followers"]
            == sent["channel"]["followers"] + closed["channel"]["history"][-1]["growth"]
        )
        assert len(closed["social"]["feed"]) == 2
        gm.rewind("bay", closed["revision"])
        assert view(gm)["channel"]["posts"] == sent["channel"]["posts"]


def test_guest_joins_once_and_starts_public_rumour(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        gm.gm_npc("bay", "Jo Lin", card="age=29")
        gm.gm_npc("bay", "Bo", card="age=14")
        gm.gm_npc("bay", "Kit")
        first = choose(gm, "start")
        assert "guest" in first["social"]["offers"]
        command = first["social"]["offers"]["guest"]["command"]
        for name in ("Bo", "Kit", "Kai", "Ghost", ""):
            act(gm, command + "|" + name, reject=True)
        state = send(gm, "guest", "Jo")
        air = state["channel"]["live"]
        assert air["guest"] == "Jo Lin"
        assert air["online"] == first["channel"]["live"]["online"] * 3 // 2
        assert air["mood"] == 70
        assert state["fame"] == 2
        assert state["rumors"][-1]["about"] == ["Iris", "Jo Lin"]
        assert "guest" not in state["social"]["offers"]
        act(gm, command + "|Jo Lin", reject=True)


@pytest.mark.parametrize(
    "followers,tier", [(499, 0), (500, 1), (5000, 2), (50000, 3), (250000, 4)]
)
def test_legacy_channel_transfer_is_opt_in_and_never_adds_duplicate_followers(
    tmp_path, followers, tier
):
    from test_campaign_employment import legacy

    from tools.import_campaign import transfer

    private = "Private draft"
    world = {
        "эпоха": "современность",
        "соцсети": {
            "Kai": {"подписчики": followers, "посты": [{"что": private}]},
            "Iris": {"подписчики": 55},
        },
        "стримы": {
            "Kai": {
                "подписчики": 20,
                "сессий": 11,
                "заработано": 375,
                "эфир": {"тема": private},
            },
            "Iris": {"подписчики": 65},
        },
        "снаряга": {"Kai": {"камера": 2, "оформление": 1, "прочее": private}},
    }
    src = legacy(tmp_path, [], world=world)
    dest = tmp_path / "game.db"
    before = src.read_bytes()
    assert transfer(src, dest, "p", "bay").get("channels") == 0
    stats = transfer(src, dest, "p", "bay", with_channels=True)
    assert stats["channels"] == 2 and stats["skipped_live"] == 1
    assert not dest.exists() and private not in str(stats)
    assert transfer(src, dest, "p", "bay", with_channels=True, apply=True) == stats | {
        "applied": True
    }
    assert before == src.read_bytes()
    with opened(tmp_path) as gm:
        assert private not in json.dumps(gm._read("bay"))
        state = view(gm, "Kai")
        assert state["channel"] == {
            "followers": followers,
            "gear": {"camera": 2, "overlay": 1},
            "sessions": 11,
            "earned": 375,
            **{0: {}, 1: {}, 2: {"fans": 50}, 3: {"fans": 500}, 4: {"fans": 3000}}[tier],
        }
        assert state["social"]["summary"].startswith(gm.lines["social"]["tiers"][tier])
        assert view(gm)["channel"]["followers"] == 65
        new = send(gm, "post", "Arrival", "Kai")
        assert new["channel"]["followers"] > followers
        if tier == 0:
            assert gm.lines["social"]["tiers"][1] in new["last"]
        if followers >= 50000:
            assert new["fame"] == 1


@pytest.mark.parametrize("bad", [True, -1, 4, "three", {}])
def test_invalid_level_cannot_create_a_channel(tmp_path, bad):
    from test_campaign_employment import legacy

    from tools.import_campaign import transfer

    src = legacy(
        tmp_path, [], world={"эпоха": "будущее", "снаряга": {"Iris": {"камера": bad}}}
    )
    with pytest.raises(ValueError):
        transfer(src, tmp_path / "game.db", "p", "bay", apply=True, with_channels=True)
    assert not (tmp_path / "game.db").exists()


@pytest.mark.parametrize(
    "lang,phrase",
    [
        ("ru", "Публикую пост: Закат в порту"),
        ("en", "Publish post: Ferry crossing"),
        ("ja", "投稿する：港の夕日"),
        ("zh", "发布动态：海港日落"),
    ],
)
def test_spoken_post_is_explicit_and_isolated(tmp_path, lang, phrase):
    with opened(tmp_path, lang) as gm:
        start(gm)
        assert not gm.local_command(gm._read("bay"), "“" + phrase + "”")
        result = json.loads(gm.play("bay", phrase, view(gm)["revision"], hero="Kai"))
        assert "error" not in result
        state = view(gm, "Kai")
        assert (
            state["channel"]["posts"][-1]["caption"]
            == phrase.replace("：", ":").partition(":")[2].strip()
        )
        assert not view(gm).get("channel")


@pytest.mark.parametrize("era", ["old", "fantasy"])
def test_no_social_account_before_modern_era(tmp_path, era):
    with opened(tmp_path) as gm:
        start(gm, era)
        state = view(gm)
        assert not state["social"]
        act(gm, "social post|news", reject=True)


def test_history_only_shows_last_ten_and_ignores_old_buttons(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        button = view(gm)["social"]["offers"]["post"]["command"]
        act(gm, button + "|First")
        act(gm, button + "|Repeated", reject=True)
        for i in range(10):
            state = send(gm, "post", f"Event {i}")
        assert len(state["social"]["feed"]) == 10
        assert "Event 9" in state["social"]["feed"][0]
        assert "Event 0" in state["social"]["feed"][-1]
        assert not any("First" in line for line in state["social"]["feed"])


@pytest.mark.parametrize(
    "phrase,kind",
    [
        ("Выкладываю селфи у причала", "post"),
        ("Публикую анонс стрима в восемь", "announce"),
        ("I post a photo of the harbour", "post"),
        ("港の写真を投稿する", "post"),
        ("我发布一张码头照片", "post"),
    ],
)
def test_table_recognizes_explicit_posts_without_treating_dialogue_as_a_post(
    tmp_path, phrase, kind
):
    with opened(tmp_path) as gm:
        start(gm)
        state = gm._read("bay")
        command = gm.local_command(state, phrase)
        assert command and command.startswith(
            view(gm)["social"]["offers"][kind]["command"] + "|"
        )
        for text in (
            "Не выкладываю фото",
            "Выкладываю ему всё",
            "Выкладываю ему фото",
            "Выкладываю фото?",
            "Я думаю, что выкладываю фото",
            "I did not post a photo",
            "写真を投稿しない",
            "我不发布照片",
            f"«{phrase}»",
        ):
            assert not (gm.local_command(state, text) or "").startswith("social ")


def test_old_channel_without_explicit_era_uses_modern_default(tmp_path):
    from test_campaign_employment import legacy

    from tools.import_campaign import transfer

    src = legacy(tmp_path, [], world={"соцсети": {"Iris": {"подписчики": 631}}})
    transfer(src, tmp_path / "game.db", "p", "bay", with_channels=True, apply=True)
    with opened(tmp_path) as gm:
        state = view(gm)
        assert state["channel"]["followers"] == 631
        assert "post" in state["social"]["offers"]
        assert "start" in state["broadcast"]["offers"]
