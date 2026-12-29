"""Verify the link between in-game followers, fan meetings, news and interviews."""

import json

import pytest
from test_campaign_broadcast import choose, start
from test_campaign_employment import act, legacy, opened, view
from test_campaign_social import send

from tools.import_campaign import transfer


def restore(tmp_path, followers=5000, fans=None, era="современность", **values):
    world = {"эпоха": era, "соцсети": {"Kai": {"подписчики": followers}}}
    if fans is not None:
        world["фанаты"] = {"Kai": {"фан-клуб": fans, **values}}
    src = legacy(tmp_path, [], world=world)
    dest = tmp_path / "game.db"
    assert transfer(src, dest, "p", "bay")["channels"] == 0
    return transfer(src, dest, "p", "bay", apply=True, with_channels=True)


@pytest.mark.parametrize(
    "n,want", [(4999, 0), (5000, 50), (50000, 500), (250000, 3000), (3000000, 20000)]
)
def test_an_imported_creator_starts_with_a_club(tmp_path, n, want):
    restore(tmp_path, n)
    with opened(tmp_path) as gm:
        s = view(gm, "Kai")
        assert s["channel"].get("fans", 0) == want
        assert ("meetup" in s["social"]["offers"]) == (want >= 50)
        assert not view(gm).get("channel")


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
@pytest.mark.parametrize("size,want", [(50, 250), (1010, 5000)])
def test_meeting_is_personal_paid_once_and_reversible(tmp_path, lang, size, want):
    restore(tmp_path, 50000, size, встречи=2, подарки=3, имя="private name")
    with opened(tmp_path, lang) as gm:
        before = view(gm, "Kai")
        assert "private name" not in json.dumps(before)
        assert before["channel"]["fans"] == size
        command = before["social"]["offers"]["meetup"]["command"]
        act(gm, command + "|other", "Kai", reject=True)
        state = act(gm, command, "Kai")
        assert state["channel"]["meetings"] == 3
        assert state["channel"]["earned"] == 0
        assert state["coins"] - before["coins"] == want
        assert state["payments"][-1]["amount"] == want
        assert "meetup" not in state["social"]["offers"]
        assert view(gm)["coins"] == 10
        act(gm, command, "Kai", reject=True)
    with opened(tmp_path, lang) as gm:
        assert "meetup" not in view(gm, "Kai")["social"]["offers"]
        gm.rewind("bay", state["revision"])
        assert view(gm, "Kai")["coins"] == before["coins"]
        act(gm, command, "Kai", reject=True)
        act(gm, view(gm, "Kai")["social"]["offers"]["meetup"]["command"], "Kai")
        for _ in range(2):
            act(gm, "wait 480m")
        assert "meetup" in view(gm, "Kai")["social"]["offers"]


def test_midnight_growth_and_city_standing_apply_to_both_heroes(tmp_path):
    restore(tmp_path, 5000, 20)
    with opened(tmp_path) as gm:
        act(gm, "standing town|-70")
        for _ in range(2):
            act(gm, "wait 480m")
        for who in ("Iris", "Kai"):
            assert view(gm, who)["channel"]["fans"] == 400
        assert view(gm)["channel"]["followers"] == 0


def test_finish_reaches_the_fan_floor_for_a_recognised_creator(tmp_path):
    restore(tmp_path, 50000, 5)
    with opened(tmp_path) as gm:
        choose(gm, "start", "Kai")
        act(gm, "wait 15m", "Kai")
        state = choose(gm, "end", "Kai")
        growth = state["channel"]["history"][-1]["growth"]
        assert growth >= 10
        assert state["channel"]["fans"] == max(400, 5 + growth // 10)


@pytest.mark.parametrize("amount", [-1, True, 1.1, "-15", "1e5", {}])
def test_bad_fan_counts_abort_transfer(tmp_path, amount):
    with pytest.raises(ValueError):
        restore(tmp_path, 5000, amount)


@pytest.mark.parametrize(
    "lang,interview,article,meet",
    [
        ("ru", "Даю интервью", "Разгромная статья", "Провожу фан-встречу"),
        ("en", "Give an interview", "Critical article", "Hold a fan meeting"),
        ("ja", "取材に答える", "批判記事", "ファンミーティングを開く"),
        ("zh", "接受采访", "批评报道", "举办粉丝见面会"),
    ],
)
def test_public_news_reaches_contacts_and_interview_closes_one_story(
    tmp_path, lang, interview, article, meet
):
    restore(tmp_path, 5000, 55)
    with opened(tmp_path, lang) as gm:
        gm.gm_npc("bay", "Mina")
        gm.gm_npc("bay", "Bo")

        def speak(text):
            return gm.local_command(gm._read("bay"), text) or ""

        first = act(gm, speak(article + ": Missed ferry | Pilot missed the ferry"))
        assert first["simulation"]["standing"]["town"] == -6
        assert first["channel"]["scandals"] == 1
        assert first["channel"]["followers"] == 150
        for who in ("Mina", "Bo"):
            assert (
                first["simulation"]["knowledge"][who][-1]["факт"]
                == "Pilot missed the ferry"
            )
        assert "Missed ferry" in view(gm, "Kai")["social"]["summary"]
        current = act(gm, speak(interview + ": Dock repairs"))
        assert current["simulation"]["standing"]["town"] == -1
        assert current["channel"]["followers"] == 550
        assert current["press"][-1]["closed"] == 1
        assert "interview" not in current["social"]["offers"]
        assert not speak(interview + ": Dock repairs").startswith("social ")
        assert not speak("«" + meet + "»").startswith("social ")
        assert not speak(meet + "?").startswith("social ")
        assert not speak(meet).startswith("social ")
        assert "Dock repairs" in current["last"]
        assert "interview" in view(gm, "Kai")["social"]["offers"]
        assert (
            json.loads(gm.gm_story("bay"))["simulation"]["social"]["headline"]
            == "Missed ferry"
        )


def test_praise_interview_and_history_have_distinct_effects(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        for n in range(9):
            move = gm.local_command(gm._read("bay"), f"Positive article: Ferry {n}")
            s = act(gm, move)
        assert s["simulation"]["standing"]["town"] == 27
        assert s["channel"]["followers"] == 2250
        assert len(s["press"]) == 8 and s["press"][0]["headline"] == "Ferry 1"
        assert send(gm, "interview", "Ferry")["channel"]["followers"] == 2650


def test_press_history_includes_the_story_and_only_the_right_hero_can_respond(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        move = gm.local_command(
            gm._read("bay"), "Critical article: Lost ship | The pilot missed the ferry"
        )
        s = act(gm, move)
        assert "The pilot missed the ferry" in s["social"]["articles"][0]
        assert "Iris" in s["social"]["articles"][0]
        other = send(gm, "interview", "Storm", "Kai")
        assert "closed" not in other["press"][0]
        assert send(gm, "interview", "Fog")["press"][0]["closed"] == 1
        assert "Response published" in view(gm, "Kai")["social"]["articles"][0]


def test_news_tick_is_deterministic_and_stops_after_cooling(tmp_path):
    import random

    from plugins.gm import publicity
    from plugins.gm.campaigns import Party

    with opened(tmp_path) as gm:
        start(gm)
        s = gm._read("bay")
        p = Party(s)
        ch = publicity.account(s)
        day = next(
            i
            for i in range(2, 100)
            if random.Random(f"press:{p.key}:{i - 1}").randint(1, 2) == 1
        )
        ch.update(followers=10000, scandals=1, scandal_day=day - 1)
        s["hour"] = (day - 1) * 24
        for _ in range(2):
            publicity.tick(p, p.total() - 1, gm.lines["social"])
        assert len(s["press"]) == 1 and ch["scandals"] == 2
        assert s["ledger"]["репутация"]["город"] == -6
        s["hour"] += 24 * 6
        publicity.tick(p, p.total() - 1, gm.lines["social"])
        assert ch["scandals"] == 0 and len(s["press"]) == 1


def test_barter_and_disabled_reputation_do_not_create_paid_meetings_or_articles(
    tmp_path,
):
    from plugins.gm import feed
    from plugins.gm.campaigns import Party

    with opened(tmp_path) as gm:
        start(gm, world="Barter village")
        s = gm._read("bay")
        s["disabled"] = ["reputation"]
        s["channel"] = {"fans": 100, "followers": 240}
        p = Party(s)
        assert "meetup" not in feed.kinds(p)
        assert feed.spoken(p, "Critical article: Ferry") is None
        feed.perform(p, ("interview", "River"), gm.lines["social"])
        assert "репутация" not in s["ledger"]
        assert s["channel"]["followers"] == 640


def test_future_income_and_imported_cooldown(tmp_path):
    restore(tmp_path, 5000, 50, era="будущее", встреча_день=1)
    with opened(tmp_path) as gm:
        assert "meetup" not in view(gm, "Kai")["social"]["offers"]
        for _ in range(2):
            act(gm, "wait 480m")
        before = view(gm, "Kai")
        command = before["social"]["offers"]["meetup"]["command"]
        after = act(gm, command, "Kai")
        assert after["coins"] - before["coins"] == 2500


@pytest.mark.parametrize(
    "currency,expected",
    [("USD", 2000), ("CR", 20000), ("KRW", 2700000), ("JPY", 300000), ("GBP", 1600)],
)
def test_meeting_matches_local_rounded_payout(currency, expected):
    from plugins.gm.publicity import income

    assert income({"economy": {"unit": currency}}, {"fans": 401}) == expected


def test_transfer_carries_only_the_numeric_news_cycle(tmp_path):
    world = {
        "эпоха": "современность",
        "соцсети": {"Kai": {"подписчики": 120, "скандал": 2, "спад_скандала": 2}},
        "пресса": {"статьи": [{"факт": "old private draft"}]},
        "фанаты": {"Iris": {"фан-клуб": 90, "встречи": 3, "встреча_день": 4}},
    }
    src = legacy(tmp_path, [], world=world, day=4)
    dest = tmp_path / "game.db"
    report = transfer(src, dest, "p", "bay", with_channels=True, apply=True)
    assert report["fan_clubs"] == 1 and report["news_cycles"] == 1
    with opened(tmp_path) as gm:
        assert "old private draft" not in str(gm._read("bay"))
        assert "meetup" not in view(gm)["social"]["offers"]
        kai = view(gm, "Kai")["channel"]
        assert (kai["scandals"], kai["scandal_day"]) == (2, 2)
        for _ in range(2):
            act(gm, "wait 480m")
        assert view(gm, "Kai")["channel"]["scandals"] == 1
