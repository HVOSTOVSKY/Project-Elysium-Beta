"""Time, location and attendance in persistent free campaigns."""

import json
from types import SimpleNamespace

import pytest

from ely.core.store import Store
from plugins.gm.plugin import GameMaster


def open_game(path):
    gm = GameMaster()
    gm.setup(SimpleNamespace(store=Store(path)))
    return gm


@pytest.fixture
def game(tmp_path):
    gm = open_game(tmp_path / "town.db")
    try:
        gm.gm_create("pier", "Port", "Find a pilot", "Iris")
        for place in ("Studio", "Depot", "Garden"):
            gm.gm_place("pier", place)
        do(gm, "date 2024-03-01")
        do(gm, "wait 07:00")
        yield gm
    finally:
        gm.db.close()


def state(game):
    return json.loads(game.gm_state("pier"))


def do(game, action):
    before = state(game)
    got = json.loads(game.gm_act("pier", action, before["revision"]))
    assert got.get("revision") == before["revision"] + 1, (action, got.get("error"))
    return got


def where(game):
    return state(game)["npcs"]["Kai"]["location"]


@pytest.mark.parametrize(
    "plan",
    [
        "будни 07:30–17:30 — Studio; пт 9-11 — Depot; день 1 9:30-10 — Garden",
        "weekdays 07:30-17:30 — Studio; Friday 9-11 — Depot; day 1 9:30-10 — Garden",
        "平日 07:30-17:30 — Studio; 金曜 9-11 — Depot; 1日目 9:30-10 — Garden",
        "工作日 07:30-17:30 — Studio; 星期五 9-11 — Depot; 第1天 9:30-10 — Garden",
    ],
)
def test_clock_precedence_and_weekends(game, plan):
    game.for_campaign("pier").gm_npc("Kai", routine=plan)
    assert where(game) == "Port"
    do(game, "wait 30m")
    assert where(game) == "Studio"
    do(game, "wait 90m")
    assert where(game) == "Depot"
    do(game, "wait 30m")
    assert where(game) == "Garden"
    do(game, "wait 30m")
    assert where(game) == "Depot"
    do(game, "wait 1")
    assert where(game) == "Studio"
    do(game, "wait 24")
    assert where(game) == "Port"


def test_midnight_shift_starts_on_named_day_and_survives_restart(game, tmp_path):
    game.gm_npc("pier", "Kai", routine="пт 22-02 — Depot; выходные утро — Garden")
    do(game, "wait 17")
    assert where(game) == "Depot"
    with_game = open_game(tmp_path / "town.db")
    try:
        assert where(with_game) == "Depot"
        do(with_game, "wait 2")
        assert where(with_game) == "Port"
        do(with_game, "wait 3")
        assert where(with_game) == "Garden"
    finally:
        with_game.db.close()


def test_messages_use_time_sent_not_time_of_reading(game):
    game.gm_npc("pier", "Kai", routine="07:10-07:20 — Studio; 07:20-10:00 — Depot")
    do(game, "message Kai|Where are you?")
    later = do(game, "wait 1")
    assert "Studio" in later["inbox"][-1]["текст"]
    assert where(game) == "Depot"
    assert "07:10" in later["last"] and "07:20" in later["last"]


def test_schedule_editing_does_not_erase_character_or_previous_days(game):
    party = game.for_campaign("pier")
    party.gm_npc("Kai", who="Pilot", attitude=40, routine="утро — Studio, день — Depot")
    before = json.loads(party.gm_npcs())["Kai"]
    assert before["attitude_points"] == 40 and before["trust"] == 4
    party.gm_npc("Kai", who="Iris", routine="день 2 утро — Garden")
    person = json.loads(party.gm_npcs())["Kai"]
    assert person["trust"] == 4 and person["role"] == "Pilot"
    assert person["attitude_points"] == before["attitude_points"]
    assert where(game) == "Studio"
    assert state(game)["simulation"]["routines"]["Kai"]["next"]["place"] == "Depot"
    later = do(game, "wait 24")
    assert where(game) == "Garden"
    game.rewind("pier", later["revision"])
    assert where(game) == "Studio"


def test_text_only_activity_and_time_override(game):
    game.gm_npc(
        "pier", "Kai", routine="утро — сверяет карты, день — Studio — чинит станок"
    )
    first = state(game)
    assert first["simulation"]["routines"]["Kai"]["activity"] == "сверяет карты"
    assert where(game) == "Port"
    game.panel_action(
        "pier", first["revision"], "edit", {"op": "time", "value": "01.03.2024, 13:15"}
    )
    assert where(game) == "Studio"
    assert (
        "чинит станок"
        in json.loads(game.gm_story("pier"))["simulation"]["routines"]["Kai"][
            "activity"
        ]
    )


def test_auto_and_manual_routes_and_rejection(game):
    game.gm_npc("pier", "Kai", places="Studio,Depot")
    do(game, "schedule Kai|auto")
    do(game, "wait 4")
    assert where(game) in ("Studio", "Depot")
    do(game, "schedule Kai|06:00=Port;14:00=Garden")
    assert where(game) == "Port"
    stable = state(game)
    for bad in [
        "25:00=Studio",
        "09:00=Nowhere",
        "утро — ",
        "09:00-11:72 — Depot",
        "некорректно",
    ]:
        assert "error" in json.loads(
            game.gm_act("pier", "schedule Kai|" + bad, stable["revision"])
        )
        assert state(game) == stable
    do(game, "wait 14:00")
    assert where(game) == "Garden"
    do(game, "schedule Kai|clear")
    assert where(game) == "Port"
    assert "Kai" not in state(game)["simulation"]["routines"]


def test_old_text_schedule_is_read_without_mutating_legacy_save(game):
    game.gm_npc("pier", "Kai")
    legacy = game._read("pier")
    legacy["npcs"]["Kai"]["routine"] = "будни утро — Depot, день — Studio"
    blob = json.dumps(legacy)
    game.db.execute("UPDATE gm_campaign SET world=? WHERE campaign='pier'", (blob,))
    game.db.commit()
    assert where(game) == "Depot"
    assert (
        game.db.execute(
            "SELECT world FROM gm_campaign WHERE campaign='pier'"
        ).fetchone()[0]
        == blob
    )
    do(game, "wait 5")
    assert where(game) == "Studio"
    do(game, "wait 24")
    assert where(game) == "Port"


def test_panel_edits_validate_revision_and_do_not_advance_clock(game):
    game.gm_npc("pier", "Kai", who="Pilot")
    original = state(game)
    payload = {"op": "npc_schedule", "name": "Kai", "value": "morning — Depot"}
    game.panel_action("pier", original["revision"], "edit", payload)
    assert where(game) == "Depot"
    changed = state(game)
    assert (
        changed["hour"] == original["hour"]
        and changed["revision"] == original["revision"] + 1
    )
    for revision, raw in [
        (original["revision"], "clear"),
        (changed["revision"], "25:45=Port"),
    ]:
        with pytest.raises(ValueError):
            game.panel_action("pier", revision, "edit", {**payload, "value": raw})
        assert state(game) == changed
    game.panel_action("pier", changed["revision"], "system_toggle", {"name": "routine"})
    assert not state(game)["simulation"]["routines"]
    do(game, "wait 6")
    assert where(game) == "Depot"
    game.panel_action(
        "pier", state(game)["revision"], "system_toggle", {"name": "routine"}
    )
    assert where(game) == "Port"


def test_chat_plan_and_forecast_are_bound_to_campaign(game):
    from ely.conversation import campaign
    from ely.i18n import LANGUAGES, pack

    game.gm_npc("pier", "Kai")
    game.gm_create("other", "Port", "Flight", "Iris")
    game.gm_npc("other", "Kai")
    result = campaign(
        game,
        "routine pier Kai | morning — Depot; day 3 12-15 — Studio",
        pack("en")["game"],
    )
    assert "Depot" in result and "03.03.2024" in result
    revision = state(game)["revision"]
    for lang in LANGUAGES:
        labels = pack(lang)["game"]
        text = campaign(game, "routine pier", labels)
        assert "Kai" in text and "Depot" in text and "03.03.2024" in text
        assert "Depot" not in campaign(game, "routine other", labels)
    assert state(game)["revision"] == revision


def test_offscreen_plan_ticks_at_deadlines_and_rewinds(game):
    game.gm_npc("pier", "Kai", place="Depot")
    do(game, "plan Kai|Починить катер|Купил насос;Проверил мотор;Спустил катер|полчаса")
    start = state(game)["simulation"]["minutes"]
    assert "Купил насос" not in do(game, "wait 29m")["last"]
    later = do(game, "wait 32m")
    assert "Купил насос" in later["last"] and "Проверил мотор" in later["last"]
    assert later["npcs"]["Kai"]["project"]["since"] == start + 60
    end = do(game, "wait 29m")
    assert "Спустил катер" in end["last"] and "Починить катер" in end["last"]
    assert "Спустил катер" not in do(game, "wait 60m")["last"]
    game.rewind("pier", state(game)["revision"], steps=2)
    assert state(game)["npcs"]["Kai"]["project"]["done"] == 2
    do(game, "plan Kai|-")
    assert "project" not in state(game)["npcs"]["Kai"]


@pytest.mark.parametrize(
    ("pace", "minutes"),
    [
        ("два дня", 2880),
        ("полгода", 262800),
        ("3h", 180),
        ("1.5 hours", 90),
        ("2時間", 120),
        ("3天", 4320),
    ],
)
def test_project_pace_and_manual_advance(game, pace, minutes):
    game.gm_npc("pier", "Kai")
    do(game, "plan Kai|Study|Charts -> Tide → Sailing|" + pace)
    later = do(game, "plan Kai|+2")
    project = later["npcs"]["Kai"]["project"]
    assert project["pace"] == minutes and project["done"] == 2
    assert project["since"] == later["simulation"]["minutes"]
    for invalid in ("+0", "do|a|zero", "do|a|0h", "do|a|1d|more"):
        assert "error" in json.loads(
            game.gm_act("pier", "plan Kai|" + invalid, later["revision"])
        )
        assert later == state(game)


def test_optional_planning_is_scoped_and_rechecks_revision(game):
    game.gm_npc("pier", "Kai", who="Pilot", wants="Repair ship")
    game.gm_npc("pier", "Mara", wants="Private information")
    game.gm_create("elsewhere", "Station", "Secret code", "Cora")
    sent = []

    def answer(messages, *args, **kwargs):
        sent.append(str(messages))
        if len(sent) == 1:
            do(game, "wait 1m")
        return {
            "first": "Buy paint",
            "second": "Fix boat",
            "third": "Launch",
            "pace": "2h",
        }

    game.ctx.cfg = SimpleNamespace(locale="en")
    game.ctx.llm = SimpleNamespace(chat_json=answer)

    def generate():
        return game.panel_action(
            "pier", state(game)["revision"], "npc_generate", {"name": "Kai"}
        )

    with pytest.raises(ValueError):
        generate()
    assert "project" not in state(game)["npcs"]["Kai"]
    generate()
    assert len(sent) == 2 and all(
        "Secret code" not in raw and "Private information" not in raw for raw in sent
    )
    assert "Repair ship" in sent[0]
    assert "Buy paint" in do(game, "wait 2")["last"]
    with pytest.raises(ValueError):
        generate()
    assert len(sent) == 2


def test_large_cast_keeps_current_activity_and_progress_in_narration(game):
    game.gm_npc("pier", "Kai", routine="morning — watch; evening — Depot")
    for i in range(10):
        game.gm_npc(
            "pier",
            f"N{i}",
            place="Garden",
            notes="x" * 420,
            routine="morning — Garden; evening — Studio",
        )
    do(game, "plan Kai|Study|Charts;Tide|2h")
    do(game, "plan Kai|+1")
    game.gm_create("second", "Never show this", "Other", "Thea")
    sent = []

    def capture(messages, *args, **kwargs):
        sent.append(messages[-1]["content"])
        return {"narration": "Kai studies."}

    game.ctx.cfg = SimpleNamespace(locale="en")
    game.ctx.llm = SimpleNamespace(chat_json=capture)
    assert "narration" in json.loads(game.gm_narrate("pier"))
    assert "Never show this" not in sent[0]
    scene = json.loads(sent[0])["cast_now"]
    assert scene["Kai"]["activity"] == "watch"
    assert scene["Kai"]["completed"] == "Charts"
    assert scene["Kai"]["next_step"] == "Tide" and len(scene) <= 6


def test_merge_reopens_the_entire_schedule_and_accepts_short_hours(game):
    game.gm_npc("pier", "Kai", routine="7-10 Studio")
    game.gm_npc("pier", "Kai", routine="evening — Depot")
    original = state(game)
    raw = original["npcs"]["Kai"]["routine"]
    game.panel_action(
        "pier",
        original["revision"],
        "edit",
        {"op": "npc_schedule", "name": "Kai", "value": raw},
    )
    assert where(game) == "Studio" and "Depot" in raw


def test_chat_forecast_includes_projects_without_a_schedule(game):
    from ely.conversation import timetable
    from ely.i18n import pack

    game.gm_npc("pier", "Kai")
    do(game, "plan Kai|Study|Charts;Tide|2h")
    msg = timetable(state(game), pack("en")["game"])
    assert "Study" in msg and "0/2" in msg and "Charts" in msg
