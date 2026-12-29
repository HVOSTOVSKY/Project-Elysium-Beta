"""A change of speaker must not pause another patient's clock."""

from types import SimpleNamespace

import pytest

from ely.core.store import Store
from modules.communications.local_web.game import GameMixin
from plugins.gm.plugin import GameMaster


def connect(path, locale):
    game = GameMaster()
    game.setup(SimpleNamespace(store=Store(path), cfg=SimpleNamespace(locale=locale)))
    client = GameMixin()
    client.app = SimpleNamespace(
        registry=SimpleNamespace(plugins={"gm": SimpleNamespace(instance=game)})
    )
    return client


@pytest.fixture
def party(tmp_path, request):
    client = connect(tmp_path / "party.db", getattr(request, "param", "en"))
    gm = client._gm()
    try:
        gm.gm_create("port", "Port", "Find the ferry", "Iris")
        gm.gm_hero("port", "second", "Kit", hp=20)
        yield client
    finally:
        gm.db.close()


def move(client, hero, action, **data):
    revision = client.game_state("port", hero)["revision"]
    return client.game_act(
        dict(party="port", hero=hero, revision=revision, action=action, **data)
    )


@pytest.mark.parametrize("patient,other", [("Iris", "Kit"), ("Kit", "Iris")])
def test_discharge_on_other_players_turn_survives_restart_and_rewind(
    party, tmp_path, patient, other
):
    move(party, patient, "injury wrist|2")
    move(party, patient, "illness Flu|2")
    offer = party.game_state("port", patient)["clinic"]["hosp"][1]
    move(party, patient, "clinic", what=offer["key"])
    admitted = party.game_state("port", patient)
    assert admitted["ward"]["fee"] == offer["price"]
    assert not party.game_state("port", other)["simulation"]["ward"]
    move(party, other, "wait 24")
    mid = party.game_state("port", patient)
    assert mid["simulation"]["disease"]["стадия"] == "затихает"
    assert mid["hp"] == min(admitted["hp"] + 5, admitted["max_hp"])
    move(party, other, "wait 1439m")
    reopened = connect(tmp_path / "party.db", "en")
    try:
        before = reopened.game_state("port", patient)
        assert before["clinic"]["status"] and "travel" not in before["actions"]
        after = move(reopened, other, "wait 1m")
        assert after["last"].count(f"{patient} · Discharged") == 1
        recovered = reopened.game_state("port", patient)
        assert (
            not recovered["simulation"]["ward"]
            and not recovered["simulation"]["disease"]
        )
        assert (
            recovered["hp"] == recovered["max_hp"] and "travel" in recovered["actions"]
        )
        assert recovered["simulation"]["debt"] == admitted["simulation"]["debt"]
        assert not reopened.game_state("port", other)["simulation"]["debt"]
        with pytest.raises(ValueError, match="stale"):
            reopened.game_act(
                {
                    "party": "port",
                    "hero": other,
                    "revision": before["revision"],
                    "action": "wait 1m",
                }
            )
        reopened._gm().rewind("port", recovered["revision"])
        assert reopened.game_state("port", patient)["ward"] == before["ward"]
        assert "Discharged" in move(reopened, other, "wait 1m")["last"]
        assert "Discharged" not in move(reopened, other, "wait 1m")["last"]
    finally:
        reopened._gm().db.close()


def test_bleeding_accumulates_across_speakers_once(party):
    move(party, "Kit", "injury arm|2")
    initial = party.game_state("port", "Kit")["hp"]
    owner = party.game_state("port", "Iris")["hp"]
    move(party, "Kit", "wait 29m")
    move(party, "Iris", "wait 30m")
    assert party.game_state("port", "Kit")["hp"] == initial
    move(party, "Iris", "wait 1m")
    assert party.game_state("port", "Kit")["hp"] == initial - 1
    assert party.game_state("port", "Iris")["hp"] == owner
    move(party, "Kit", "wait 60m")
    assert party.game_state("port", "Kit")["hp"] == initial - 2
    move(party, "Iris", "wait 24")
    assert party.game_state("port", "Kit")["hp"] == 0
    assert not party.game_state("port", "Iris")["ended"]


@pytest.mark.parametrize(
    "party,label",
    [("en", "Acute"), ("ru", "Острая стадия"), ("ja", "急性期"), ("zh", "急性期")],
    indirect=["party"],
)
def test_illness_on_inactive_sheet_and_in_log(party, label):
    move(party, "Kit", "illness Flu|1")
    result = move(party, "Iris", "wait 24")
    assert "Kit" in result["last"] and label in result["last"]
    patient = party.game_state("port", "Kit")
    assert any(label in item for item in patient["hero"]["state"])
    assert patient["simulation"]["disease"]["стадия"] == "остро"
    assert not party.game_state("port", "Iris")["simulation"]["disease"]


def test_personal_timers_tick_for_each_hero_world_deadline_only_once(party):
    move(party, "Kit", "habit ember")
    move(party, "Kit", "steal")
    move(party, "Kit", "court service")
    move(party, "Iris", "deadline 60|Ferry")
    result = move(party, "Iris", "wait 24")
    assert result["last"].count("Ferry") == 1
    assert "Kit · Community service" in result["last"]
    sim = party.game_state("port", "Kit")["simulation"]
    assert sim["law"]["срок"]["смен"] == 6
    assert sim["dependence"]["ember"]["тяга"] == 12
    assert not party.game_state("port", "Iris")["simulation"]["dependence"]


def test_disabled_timers_and_inactive_dead_hero_stay_unchanged(party):
    from plugins.gm.campaigns import advance

    move(party, "Kit", "illness flu|1")
    move(party, "Kit", "habit ember")
    move(party, "Kit", "injury wrist|2")
    gm = party._gm()
    before = gm._read("port")
    before["disabled"] = ["illness", "addiction"]
    after = advance(before, "wait 24", gm.lines)
    for key in ("болезни_обычные", "зависимости"):
        assert after["ledger"][key] == before["ledger"][key]
    before["disabled"] = []
    before["heroes"]["Kit"].update(hp=0, dead=True)
    after = advance(before, "wait 24", gm.lines)
    assert after["heroes"]["Kit"]["hp"] == 0
    for key in ("болезни_обычные", "зависимости"):
        assert after["ledger"][key] == before["ledger"][key]


@pytest.mark.parametrize(
    "disease,severity,base", [("грипп", 2, 500), ("простуда", 3, 200), ("Mist", 2, 300)]
)
def test_clinic_quotes_scale_with_severity_and_charge_only_once(party, disease, severity, base):
    move(party, "Kit", f"illness {disease}|{severity}")
    offer = party.game_state("port", "Kit")["clinic"]
    assert offer["actions"][0]["price"] == base * severity
    assert offer["hosp"][0]["price"] == base * severity + 400
    move(party, "Kit", "clinic", what="admit 1")
    first = party.game_state("port", "Kit")
    assert first["ward"]["fee"] == base * severity + 400
    move(party, "Iris", "wait 24")
    result = party.game_state("port", "Kit")
    assert not result.get("ward")
    assert result["simulation"]["debt"] == first["simulation"]["debt"]
    assert result["coins"] == first["coins"]


@pytest.mark.parametrize("grade,penalty", [(2, -1), (3, -3)])
def test_new_admissions_use_the_same_ward_rules_as_imported_stays(party, grade, penalty):
    import json

    move(party, "Kit", f"injury wrist|{grade}")
    move(party, "Kit", "clinic", what="admit 1")
    state = party.game_state("port", "Kit")
    assert ("Intensive care" in state["clinic"]["status"]) == (grade == 3)
    assert json.loads(party._gm().gm_check("port", "Kit", "body"))["result"]["modifier"] == penalty - 2


def test_inpatients_keep_their_seats_but_cannot_block_the_encounter(party):
    move(party, "Kit", "injury wrist|3")
    move(party, "Kit", "clinic", what="admit 1")
    gm = party._gm()
    gm.gm_enemy("port", "Shade", 5)
    gm.gm_combat("port", "Kit,Iris,Shade")
    game = party.game_state("port", "Iris")
    assert game["initiative"] == ["Iris", "Shade"]
    assert game["turn_order"] == ["Kit", "Iris", "Shade"]
    gm.gm_turn("port")
    gm.gm_turn("port")
    assert party.game_state("port", "Iris")["initiative"] == ["Iris", "Shade"]
    gm.gm_combat_end("port")
    move(party, "Iris", "wait 24")
    gm.gm_combat("port", "Kit,Iris,Shade")
    assert party.game_state("port", "Kit")["initiative"][0] == "Kit"


@pytest.mark.parametrize("grade,days", [(1, 2), (2, 7), (3, 21)])
def test_new_injury_preserves_unrelated_wound_markers(party, grade, days):
    from plugins.gm import hospital

    move(party, "Kit", f"injury wrist|{grade}")
    actor = party.game_state("port", "Kit")
    now = actor["simulation"]["minutes"]
    injury = actor["injuries"][0]
    assert injury["until"] == now + days * 1440
    actor["wounds"].extend([3, 5])
    legacy = {"part": "elbow", "severity": 1, "turn": 5}
    actor["injuries"].append(legacy)
    hospital.recover(actor, injury["until"] - 1)
    assert actor["injuries"] == [injury, legacy]
    hospital.recover(actor, injury["until"])
    assert actor["wounds"] == [3, 5]
    assert actor["injuries"] == [legacy]


def test_body_clock(party):
    import json

    gm = party._gm()
    table = gm.for_campaign("port")
    start = party.game_state("port", "Kit")["simulation"]["minutes"]
    table.gm_body("Kit", "левая лодыжка: ушиб, отекает; плечо: протез")
    kit = party.game_state("port", "Kit")
    assert kit["conditions"] == {"плечо": "протез"}
    assert len(kit["injuries"]) == 1
    hurt = kit["injuries"][0]
    assert hurt["part"] == "левая лодыжка" and hurt["severity"] == 1
    assert hurt["until"] == start + 48 * 60
    assert not kit["bleed"] and kit["hp"] == 20
    assert not party.game_state("port", "Iris").get("injuries")
    assert json.loads(gm.gm_check("port", "Kit", "body"))["result"]["modifier"] == -1
    move(party, "Iris", "wait 24")
    move(party, "Iris", "wait 24")
    recovered = party.game_state("port", "Kit")
    assert not recovered["injuries"]
    assert recovered["conditions"] == {"плечо": "протез"}
    assert json.loads(gm.gm_check("port", "Kit", "body"))["result"]["modifier"] == 0


@pytest.mark.parametrize(
    "part, injury, followup, care",
    [
        ("left ankle", "fractured", "left ankle", "healing"),
        ("левая лодыжка", "перелом", "левой лодыжке", "уже заживает"),
        ("左の足首", "骨折", "左足首", "治りかけ"),
        ("左脚踝", "骨折", "左脚踝", "正在愈合"),
    ],
)
def test_aftercare(party, part, injury, followup, care):
    table = party._gm().for_campaign("port")
    start = party.game_state("port", "Kit")["simulation"]["minutes"]
    table.gm_body("Kit", f"{part}:{injury};right ankle:bruise")
    move(party, "Iris", "wait 6")
    table.gm_body("Kit", f"{followup}:{care}")
    table.gm_body("Kit", f"{part}:{injury}")
    table.gm_body("Kit", f"{part}:pain")
    left, right = party.game_state("port", "Kit")["injuries"]
    assert left["until"] == start + 21 * 720 and left["severity"] == 3
    assert right["until"] == start + 48 * 60 and not right.get("care")
    table.gm_body("Kit", f"{followup}:{care}")
    assert party.game_state("port", "Kit")["injuries"] == [left, right]
    assert not party.game_state("port", "Kit")["conditions"]


@pytest.mark.parametrize(
    "party,part,hurt,timer,care",
    [
        ("en", "left wrist", "bruised", "Recovery", "Dressed"),
        ("ru", "левое запястье", "ушиб", "До заживления", "Перевязано"),
        ("ja", "左手首", "打撲", "回復まで", "手当て済み"),
        ("zh", "左手腕", "挫伤", "距痊愈", "已包扎"),
    ],
    indirect=["party"],
)
def test_sheet_care(party, part, hurt, timer, care):
    party._gm().gm_item("port", "bandage", "Kit")
    move(party, "Kit", "edit", op="body", key=part, value=hurt)
    state = party.game_state("port", "Kit")
    assert len(state.get("injuries", [])) == 1
    line = next(row for row in state["hero"]["state"] if part in row)
    assert timer in line and "48:00" in line and hurt in line
    assert "heal" in {row["text"] for row in state["quick_moves"]}
    count = state["bag"]["bandage"]
    move(party, "Kit", "heal")
    dressed = party.game_state("port", "Kit")
    assert dressed["bag"]["bandage"] == count - 1
    assert dressed["injuries"][0]["care"]
    assert care in next(row for row in dressed["hero"]["state"] if part in row)
    assert "heal" not in {row["text"] for row in dressed["quick_moves"]}
    assert not party.game_state("port", "Iris").get("injuries")


@pytest.mark.parametrize("phrase", [
    "I bandage my right wrist.",
    "Перевязываю правое запястье.",
    "右手首に包帯を巻く。",
    "我包扎右手腕。",
])
def test_targeted_dressing(party, phrase):
    gm = party._gm()
    gm.gm_body("port", "Iris", parts="left wrist:sprain;right wrist:fracture")
    before = party.game_state("port")
    say = {"party": "port", "hero": "Iris", "text": phrase, "revision": before["revision"]}
    party.game_say(say)
    after = party.game_state("port")
    left, right = after["injuries"]
    assert right.get("care") and not left.get("care")
    assert after["bag"]["bandage"] == 1
    assert after["history"][-1]["action"] == phrase
    assert "right wrist" in after["last"]
    for revision in [before["revision"], after["revision"]]:
        with pytest.raises(ValueError):
            party.game_say({**say, "revision": revision})
    assert gm._read("port")["turn"] == after["revision"]
    assert party.game_state("port")["bag"]["bandage"] == 1


def test_sprain_upgrade(party):
    table = party._gm().for_campaign("port")
    start = party.game_state("port", "Kit")["simulation"]["minutes"]
    table.gm_body("Kit", "правая лодыжка: ушиб; левая лодыжка: подвернута, отекает")
    table.gm_body("Kit", "правая лодыжка: перелом; левая лодыжка: уже заживает")
    rows = party.game_state("port", "Kit")["injuries"]
    assert [row["severity"] for row in rows] == [3, 2]
    assert [row["until"] - start for row in rows] == [21 * 1440, 7 * 720]
    assert [row.get("care", False) for row in rows] == [False, True]


@pytest.mark.parametrize("phrase,avoid", [
    ("I sprain my left ankle.", "I nearly sprain my left ankle."),
    ("Я подворачиваю левую лодыжку.", "Я чуть не подворачиваю левую лодыжку."),
    ("左足首を捻挫した。", "左足首を捻挫したら？"),
    ("我扭伤了左脚踝。", "我差点扭伤了左脚踝。"),
])
def test_spoken_injury(party, phrase, avoid):
    gm = party._gm()
    assert not gm.local_command(party.game_state("port", "Kit"), avoid)
    for turn in range(2):
        state = party.game_state("port", "Kit")
        party.game_say({"party": "port", "hero": "Kit", "text": phrase, "revision": state["revision"]})
        patient = party.game_state("port", "Kit")
        assert len(patient.get("injuries", [])) == 1
        assert patient["injuries"][0]["severity"] == 2
        assert patient["needs"]["боль"] == (8 if turn == 0 else 7)
        assert patient["hp"] == 20 and not patient["bleed"]
        assert not party.game_state("port", "Iris").get("injuries")
        assert patient["history"][-1]["action"] == phrase


def test_pain_repeat(party):
    gm = party._gm()
    gm.gm_form("port", "Iris", parts="left ankle:fracture")
    assert not party.game_state("port").get("injuries")
    gm.gm_form("port", "Iris")
    gm.gm_body("port", "Iris", "left ankle", "fracture")
    gm.gm_body("port", "Iris", "ankle", "pain")
    gm.gm_body("port", "Iris", "right ankle", "no fracture")
    patient = party.game_state("port")
    assert len(patient["injuries"]) == 1
    assert patient["conditions"] == {"right ankle": "no fracture"}
    move(party, "Iris", "use", item="bandage")
    after = party.game_state("port")
    assert after["injuries"][0]["care"] and after["bag"]["bandage"] == 1
    assert not any(row["text"] == "heal" for row in after["quick_moves"])
    with pytest.raises(ValueError):
        gm.gm_use("port", "Iris", "bandage")
    assert party.game_state("port")["bag"]["bandage"] == 1


def test_dress_bleeding(party):
    move(party, "Iris", "injury wrist|2")
    before = party.game_state("port")
    assert before["bleed"] == 1
    party.game_say({"party": "port", "hero": "Iris", "text": "I bandage my wrist."})
    after = party.game_state("port")
    assert after["bleed"] == 0
    assert after["bag"]["bandage"] == 1
    assert not after["wounds"]
    assert after["injuries"][0]["care"]
    move(party, "Kit", "wait 1")
    assert party.game_state("port")["hp"] == after["hp"]


def test_legacy_care(party):
    import json

    gm = party._gm()
    actor = gm._read("port")
    until = actor["hour"] * 60 + 1440
    actor["injuries"] = [{"part": "wrist", "severity": 1, "until": until, "turn": None}]
    gm.db.execute("UPDATE gm_campaign SET world=? WHERE campaign='port'", (json.dumps(actor),))
    gm.gm_body("port", "Iris", "wrist", "healing")
    assert gm._read("port")["injuries"] == actor["injuries"]
    move(party, "Kit", "wait 24")
    assert not gm._read("port")["injuries"]


@pytest.mark.parametrize("party", ["ru", "en", "ja", "zh"], indirect=True)
def test_treatment_quote_and_discharge_button_follow_one_patient(party):
    move(party, "Kit", "injury wrist|2")
    state = party.game_state("port", "Kit")
    offer = state["clinic"]["hosp"][1]
    assert offer["debt"] > 0
    button = dict(party="port", action="clinic", what=offer["key"], hero="Kit",
                  revision=state["revision"], quote=offer["quote"])
    for field in ("hero", "revision"):
        with pytest.raises(ValueError):
            party.game_act({k: v for k, v in button.items() if k != field})
    for change in ({"hero": "Iris"}, {"what": "admit 1"}, {"quote": "wrong"}):
        with pytest.raises(ValueError, match="stale"):
            party.game_act({**button, **change})
    assert party.game_state("port", "Kit")["revision"] == state["revision"]
    assert "error" not in party.game_act(button)
    with pytest.raises(ValueError, match="stale"):
        party.game_act(button)
    ward = party.game_state("port", "Kit")
    assert ward["simulation"]["debt"] == offer["debt"]
    assert not party.game_state("port", "Iris")["clinic"]["status"]
    wait = ward["clinic"]["wait"]
    assert wait["minutes"] == 1440
    assert "error" not in move(party, "Kit", "clinic_wait", quote=wait["quote"])
    move(party, "Iris", "wait 1439m")
    last = party.game_state("port", "Kit")["clinic"]["wait"]
    assert last["minutes"] == 1
    with pytest.raises(ValueError, match="stale"):
        move(party, "Kit", "clinic_wait", quote=wait["quote"])
    assert "error" not in move(party, "Kit", "clinic_wait", quote=last["quote"])
    assert not party.game_state("port", "Kit")["clinic"]["status"]
    with pytest.raises(ValueError, match="stale"):
        move(party, "Kit", "clinic_wait", quote=last["quote"])
