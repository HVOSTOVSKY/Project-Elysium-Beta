"""Rehearse a single-party transfer from a synthetic legacy SQLite snapshot."""

import json
import sqlite3
from contextlib import closing

import pytest

from tools.import_campaign import transfer


def prepare(tmp_path):
    source = tmp_path / "before.sqlite"
    with closing(sqlite3.connect(source)) as db, db:
        db.executescript("""
        CREATE TABLE gm_parties(party_key TEXT PRIMARY KEY, title TEXT,setting TEXT,story TEXT,
        tone TEXT, clock TEXT,here TEXT,chat TEXT,world TEXT);
        CREATE TABLE gm_heroes(id INTEGER PRIMARY KEY,party_key TEXT,name TEXT,player TEXT,hp INTEGER,
        hp_max INTEGER,money INTEGER,items TEXT,traits TEXT,worn TEXT);
        CREATE TABLE gm_things(party_key TEXT,name TEXT,slot TEXT,effects TEXT);
        CREATE TABLE gm_places(party_key TEXT,name TEXT,ways TEXT,been INTEGER);
        CREATE TABLE gm_npcs(party_key TEXT,name TEXT,place TEXT,who TEXT,attitude INTEGER);
        INSERT INTO gm_parties VALUES('p','Light','Port','Rescue','Quiet','{"day":3,"minute":379}','Dock','private-id','private-world');
        INSERT INTO gm_heroes VALUES(1,'p','Iris','personal',14,20,42,'["wire","wire"]','{"нрав":2}','["Coat"]');
        INSERT INTO gm_heroes VALUES(2,'p','Kai','personal',10,12,3,'[]','{}','[]');
        INSERT INTO gm_heroes VALUES(3,'other','Neighbour','private',11,13,4,'[]','{}','[]');
        INSERT INTO gm_things VALUES('p','Coat','back','{"ум":1}');
        INSERT INTO gm_places VALUES('p','Dock','["Inn"]',1);
        INSERT INTO gm_npcs VALUES('p','Ari','Inn','Pilot',2);
        """)
    return source


def test_import_preview_does_not_touch_either_profile(tmp_path):
    source = prepare(tmp_path)
    dest = tmp_path / "public.db"
    data = source.read_bytes()
    report = transfer(source, dest, "p", "bay")
    assert report["heroes"] == 2 and not dest.exists()
    assert source.read_bytes() == data
    transfer(source, dest, "p", "bay", apply=True)
    with closing(sqlite3.connect(dest)) as db:
        rows = db.execute("SELECT campaign,world FROM gm_campaign").fetchall()
    assert len(rows) == 1 and rows[0][0] == "bay"
    world = json.loads(rows[0][1])
    assert world["heroes"]["Kai"]["coins"] == 3
    assert world["hour"] == 54 and world["minute"] == 19
    assert world["gear"]["back"] == "Coat" and world["traits"]["дух"] == 2
    assert world["bag"]["wire"] == 2 and world["map"]["Dock"]["exits"] == ["Inn"]
    assert world["npcs"]["Ari"]["trust"] == 2 / 10
    assert not any(x in rows[0][1] for x in ("personal", "private", "Neighbour"))
    from types import SimpleNamespace

    from ely.core.store import Store
    from plugins.gm.plugin import GameMaster

    store = Store(dest)
    try:
        gm = GameMaster()
        gm.setup(SimpleNamespace(store=store))
        assert json.loads(gm.gm_bonuses("bay", "Iris"))["ум"] == 1
        assert json.loads(gm.gm_act("bay", "travel Inn", 0))["location"] == "Inn"
        assert json.loads(gm.gm_act("bay", "talk Ari", 1))["revision"] == 2
    finally:
        store.db.close()
    with pytest.raises(ValueError):
        transfer(source, dest, "p", "bay", apply=True)
    assert source.read_bytes() == data


def test_malformed_snapshot_is_rejected_before_any_import(tmp_path):
    source = prepare(tmp_path)
    dest = tmp_path / "public.db"
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("UPDATE gm_heroes SET items='bad json' WHERE name='Kai'")
    with pytest.raises(ValueError):
        transfer(source, dest, "p", "bay", apply=True)
    assert not dest.exists()


def test_transfer_selected_facts_and_ledger_only(tmp_path):
    source = prepare(tmp_path)
    dest = tmp_path / "new.db"
    with closing(sqlite3.connect(source)) as db, db:
        db.executescript("""
        ALTER TABLE gm_parties ADD COLUMN mode TEXT DEFAULT 'соло';
        ALTER TABLE gm_heroes ADD COLUMN scales TEXT DEFAULT '{}';
        ALTER TABLE gm_heroes ADD COLUMN look TEXT DEFAULT 'grey coat';
        ALTER TABLE gm_heroes ADD COLUMN backstory TEXT DEFAULT 'Not selected';
        UPDATE gm_heroes SET scales='{"Стойкость":55}' WHERE name='Kai';
        CREATE TABLE gm_lore(party_key TEXT,kind TEXT,text TEXT,pinned INTEGER,status TEXT);
        INSERT INTO gm_lore VALUES('p','факт','Bridge closed',1,'confirmed'),
          ('p','факт','Tower open',0,'disputed'),('p','comment','Offstage',0,'confirmed'),
          ('other','факт','Neighbour',0,'confirmed');
        CREATE TABLE gm_skills(party_key TEXT,name TEXT,trait TEXT,roots TEXT,about TEXT,adult INTEGER);
        INSERT INTO gm_skills VALUES('p','Pilot','ум','["steer"]','flight',0),
          ('p','Omitted','ум','[]','',1);
        """)
        world = {
            "банк": {
                "Kai": {"счёт": 40, "карта": "дебетовая", "extra": "Omitted"},
                "Neighbour": {"счёт": 999},
            },
            "календарь": {"старт": 59, "год": 2024},
            "unrelated": "Omitted",
        }
        db.execute(
            "UPDATE gm_parties SET world=?, clock=?",
            (json.dumps(world), '{"day":2,"part":2}'),
        )
    report = transfer(source, dest, "p", "port")
    assert report["imported_facts"] == 0 and report["skills"] == 1
    assert not dest.exists()
    report = transfer(source, dest, "p", "port", apply=True, with_facts=True)
    assert report["imported_facts"] == 2
    with closing(sqlite3.connect(dest)) as db:
        raw = db.execute("SELECT world FROM gm_campaign").fetchone()[0]
    s = json.loads(raw)
    assert s["hour"] == 43 and s["party_mode"] == "соло"
    assert s["heroes"]["Kai"]["scales"] == {"Стойкость": 55}
    assert s["ledger"]["банк"]["Kai"]["счёт"] == 40
    assert s["ledger"]["календарь"]["год"] == 2024
    assert s["notes"][0]["pinned"] and s["notes"][1]["status"] == "disputed"
    assert s["skills"]["Pilot"]["trait"] == "ум"
    assert not any(
        k in raw
        for k in ("Offstage", "Neighbour", "Omitted", "Not selected", "private")
    )


def test_import_trading_storage_and_jobs(tmp_path):
    from types import SimpleNamespace

    from ely.core.store import Store
    from plugins.gm.plugin import GameMaster

    source = prepare(tmp_path)
    dest = tmp_path / "play.db"
    with closing(sqlite3.connect(source)) as db, db:
        db.executescript("""
        CREATE TABLE gm_stash(party_key TEXT,place TEXT,item TEXT);
        CREATE TABLE gm_shops(party_key TEXT,name TEXT,kind TEXT,hours TEXT,place TEXT);
        CREATE TABLE gm_goods(party_key TEXT,shop TEXT,item TEXT,price INTEGER);
        CREATE TABLE gm_vacancies(party_key TEXT,name TEXT,place TEXT,when_text TEXT,pay INTEGER,needs TEXT);
        INSERT INTO gm_stash VALUES('p','Dock','Key'),('p','Dock','Key'),('p','Inn','Pin');
        INSERT INTO gm_shops VALUES('p','Cafe','Food','06:00-07:00','Dock'),('p','Bar','Food','22-7','Dock'),
          ('p','Books','Book','24/7','Inn'),('other','Elsewhere','Food','','Dock');
        INSERT INTO gm_goods VALUES('p','Cafe','Tea',7),('p','Bar','Tea',12),('p','Books','Journal',8),
          ('other','Cafe','Tea',1);
        INSERT INTO gm_vacancies VALUES('p','Courier','Dock','06:00-09:30',78,''),
          ('p','Captain','Dock','08-16',500,'Certificate'),('other','Hidden','Dock','06-14',50,'');
        """)
    report = transfer(source, dest, "p", "bay", apply=True)
    assert report["shops"] == report["goods"] == report["stash"] == 3
    assert report["vacancies"] == 2
    store = Store(dest)
    try:
        gm = GameMaster()
        gm.setup(SimpleNamespace(store=store))

        def get():
            return json.loads(gm.gm_state("bay"))

        def step(action, reject=False, hero=""):
            old = get()
            result = json.loads(
                gm._resolve_turn("bay", action, old["revision"], hero=hero)
            )
            if reject:
                assert result["error"] == "illegal"
                assert get() == old
            else:
                assert result["revision"] == old["revision"] + 1, result.get("error")
            return result

        step("retrieve Pin", True)
        assert step("retrieve Key")["bag"]["Key"] == 1
        assert step("retrieve Key", hero="Kai")["heroes"]["Kai"]["bag"]["Key"] == 1
        step("retrieve Key", True)
        assert step("store Key")["bag"]["Key"] == 0
        step("shop Books", True)
        first = step("shop Cafe")
        assert gm.panel_offers(first)["shop_card"]["goods"] == [
            {"item": "Tea", "price": "7"}
        ]
        step("purchase Journal", True)
        assert step("purchase Tea")["coins"] == 35
        step("shop Bar")
        with pytest.raises(ValueError):
            gm.panel_command("bay", "shop_buy", {"shop": "Cafe", "item": "Tea"})
        assert step("purchase Tea")["coins"] == 23
        step("hire Captain", True)
        card = gm.panel_offers(step("jobhunt"))["choice_card"]
        assert "Courier" in card["варианты"][0]["label"]
        assert "Hidden" not in str(card)
        cmd = gm.panel_command("bay", "choice_card", {"tag": card["tag"], "index": 0})
        assert step(cmd)["job"]["pay"] == 78
        result = step("shift")
        assert (
            result["coins"] == 101
            and result["minute"] == 30
            and result["hour"] % 24 == 9
        )
        step("purchase Tea", True)
        step("shop Cafe", True)
        step("travel Inn")
        assert step("retrieve Pin")["bag"]["Pin"] == 1
        step("shop Books")
        assert step("purchase Journal")["coins"] == 93
    finally:
        store.db.close()


def test_spellbooks_and_training_are_limited_to_the_selected_roster(tmp_path):
    source = prepare(tmp_path)
    payload = {
        "магия": {"Kai": {"чары": {"Ice": {"цена": 3, "школа": "Water"}}}},
        "форма": {"Iris": {"сила": 85}, "Neighbour": {"сила": 99}},
    }
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("UPDATE gm_parties SET world=?", (json.dumps(payload),))
    dest = tmp_path / "new.db"
    transfer(source, dest, "p", "dock", apply=True)
    with closing(sqlite3.connect(dest)) as db:
        saved = db.execute("SELECT world FROM gm_campaign").fetchone()[0]
    data = json.loads(saved)
    assert data["fitness"] == 85 and "Neighbour" not in saved
    assert data["heroes"]["Kai"]["spells"] == {"ice": {"cost": 3, "school": "Water"}}
    assert not data.get("spells")


def test_transfer_midfight_preserves_round_and_inactive_slots(tmp_path):
    source = prepare(tmp_path)
    dest = tmp_path / "public.db"
    with closing(sqlite3.connect(source)) as db, db:
        db.executescript("""
        ALTER TABLE gm_parties ADD COLUMN combat INTEGER DEFAULT 1;
        ALTER TABLE gm_parties ADD COLUMN turn_order TEXT DEFAULT '["Kai","Iris"]';
        ALTER TABLE gm_parties ADD COLUMN whose_turn TEXT DEFAULT 'Iris';
        ALTER TABLE gm_parties ADD COLUMN round_no INTEGER DEFAULT 7;
        UPDATE gm_heroes SET hp = 0 WHERE name = 'Kai';
        CREATE TABLE gm_enemies(party_key TEXT,name TEXT,hp INTEGER,hp_max INTEGER);
        INSERT INTO gm_enemies VALUES('p','Guard',4,8);
        INSERT INTO gm_enemies VALUES('p','Ghost',0,8);
        """)
    transfer(source, dest, "p", "bay", apply=True)
    with closing(sqlite3.connect(dest)) as db:
        saved = json.loads(db.execute("SELECT world FROM gm_campaign").fetchone()[0])
    assert saved["round_no"] == 7
    assert saved["turn_order"] == ["Kai", "Iris", "Guard"]
    assert saved["initiative"] == ["Iris", "Guard"]


def test_transfer_filters_hero_levels_as_well_as_skill_definitions(tmp_path):
    source = prepare(tmp_path)
    dest = tmp_path / "public.db"
    with closing(sqlite3.connect(source)) as db, db:
        db.executescript("""
        ALTER TABLE gm_heroes ADD COLUMN skills TEXT DEFAULT '{}';
        UPDATE gm_heroes SET skills='{"Pilot":52,"внимание":74,"Restricted":98,"Undeclared":2,"medicine":100}' WHERE name='Kai';
        CREATE TABLE gm_skills(party_key TEXT,name TEXT,trait TEXT,roots TEXT,adult INTEGER);
        INSERT INTO gm_skills VALUES('p','Pilot','ум','["steer"]',0),('p','Restricted','ум','[]',1),('p','Medicine','ум','[]',1);
        """)
    report = transfer(source, dest, "p", "bay", apply=True)
    with closing(sqlite3.connect(dest)) as db:
        raw = db.execute("SELECT world FROM gm_campaign").fetchone()[0]
    assert "Restricted" not in raw and "Undeclared" not in raw
    assert json.loads(raw)["heroes"]["Kai"]["levels"] == {
        "Pilot": 52,
        "внимательность": 74,
    }
    assert report["skipped_skill_levels"] == 3


def test_transfer_distinguishes_death_from_knockout(tmp_path):
    source = prepare(tmp_path)
    dest = tmp_path / "public.db"
    with closing(sqlite3.connect(source)) as db, db:
        db.executescript("""
        ALTER TABLE gm_heroes ADD COLUMN condition TEXT DEFAULT 'в строю';
        UPDATE gm_heroes SET hp=0, condition='мёртв' WHERE name='Kai';
        """)
    transfer(source, dest, "p", "bay", apply=True)
    with closing(sqlite3.connect(dest)) as db:
        saved = json.loads(db.execute("SELECT world FROM gm_campaign").fetchone()[0])
    assert saved["heroes"]["Kai"]["dead"]


def test_optional_character_import_and_visit_history(tmp_path):
    source = prepare(tmp_path)
    dest = tmp_path / "profile.db"
    card = {
        "профессия": "Guide",
        "тайна": "private",
        "мысли": "private",
        "оси": {"доверие": 41, "private": 1},
        "факты": ["Beacon"],
        "план": {
            "цель": "Repair",
            "шаги": ["Order", "Fit"],
            "шаг": 1,
            "с": 3250,
            "темп": 60,
        },
    }
    with closing(sqlite3.connect(source)) as db, db:
        db.executescript("""
        INSERT INTO gm_places VALUES('p','Inn','[]',0);
        ALTER TABLE gm_npcs ADD COLUMN routine TEXT;
        ALTER TABLE gm_npcs ADD COLUMN card TEXT;
        ALTER TABLE gm_npcs ADD COLUMN voice TEXT;
        """)
        db.execute(
            "UPDATE gm_npcs SET routine=?, card=?, voice='Soft'",
            (json.dumps({"утро": "Dock"}), json.dumps(card)),
        )
    before = source.read_bytes()
    transfer(source, dest, "p", "basic", apply=True)
    with closing(sqlite3.connect(dest)) as db:

        def campaign(key):
            raw = db.execute(
                "SELECT world FROM gm_campaign WHERE campaign=?", (key,)
            ).fetchone()[0]
            assert "private" not in raw
            return json.loads(raw)

        state = campaign("basic")
        assert state["places"] == ["Dock"] and "Inn" in state["map"]
        assert "voice" not in state["npcs"]["Ari"]
        report = transfer(source, dest, "p", "more", with_characters=True)
        assert report["routines"] == report["projects"] == 1
        assert db.execute("SELECT count(*) FROM gm_campaign").fetchone()[0] == 1
        transfer(source, dest, "p", "more", apply=True, with_characters=True)
        npc = campaign("more")["npcs"]["Ari"]
        assert npc["details"] == {"профессия": "Guide"} and npc["voice"] == "Soft"
        assert npc["axes"] == {"доверие": 41} and "facts" not in npc
        assert npc["plan"] == {"утро": "Dock"} and npc["base"] == "Inn"
        assert npc["project"] == {
            "goal": "Repair",
            "steps": ["Order", "Fit"],
            "done": 1,
            "since": 3250,
            "pace": 60,
        }
        transfer(
            source, dest, "p", "all", apply=True, with_characters=True, with_facts=True
        )
        assert campaign("all")["npcs"]["Ari"]["facts"] == ["Beacon"]
    assert source.read_bytes() == before


@pytest.mark.parametrize(
    "card, routine",
    [
        ({"план": {"цель": "X", "темп": 0}}, {}),
        ({"оси": []}, {}),
        ({}, {"bad hour": "X"}),
    ],
)
def test_invalid_character_copy_never_opens_target(tmp_path, card, routine):
    source = prepare(tmp_path)
    dest = tmp_path / "target.db"
    with closing(sqlite3.connect(source)) as db, db:
        db.executescript(
            "ALTER TABLE gm_npcs ADD COLUMN card TEXT; ALTER TABLE gm_npcs ADD COLUMN routine TEXT;"
        )
        db.execute(
            "UPDATE gm_npcs SET card=?, routine=?",
            (json.dumps(card), json.dumps(routine)),
        )
    with pytest.raises(ValueError):
        transfer(source, dest, "p", "port", with_characters=True, apply=True)
    assert not dest.exists()


def test_import_route_minutes_only_between_known_exits(tmp_path):
    source=prepare(tmp_path)
    dest=tmp_path / "public.db"
    def set_edges(minutes):
        world={"дороги":{"dock|inn":minutes,"private|inn":240,"other|private":3}}
        with closing(sqlite3.connect(source)) as db, db:
            db.execute("UPDATE gm_parties SET world=? WHERE party_key='p'",(json.dumps(world),))
    set_edges(19)
    report=transfer(source,dest,"p","pier")
    assert report["roads"]==1 and not dest.exists()
    for invalid in (False, -20, 0, 5800, "40"):
        set_edges(invalid)
        with pytest.raises(ValueError):
            transfer(source,dest,"p","pier",apply=True)
        assert not dest.exists()
    set_edges(19)
    transfer(source,dest,"p","pier",apply=True)
    with closing(sqlite3.connect(dest)) as db:
        raw=db.execute("SELECT world FROM gm_campaign WHERE campaign='pier'").fetchone()[0]
        state=json.loads(raw)
    assert state["ledger"]["дороги"]=={"dock|inn":19}
    assert "private" not in raw


def test_transfer_reviewed_hero_habits_and_play_them(tmp_path):
    from types import SimpleNamespace

    from ely.core.store import Store
    from plugins.gm.plugin import GameMaster

    source = prepare(tmp_path)
    dest = tmp_path / "profile.db"
    habits = [
        {"когда": "после сна", "что": "Завтрак", "вкл": False, "канон": "private"},
        {
            "когда": "при встрече",
            "кто": "Мансуром",
            "что": "Поклон",
            "вкл": True,
            "до": 3,
        },
        {"когда": "всегда", "что": "Давно ушло", "до": 2},
        {"когда": "после сна", "что": "завтрак", "вкл": True},
        {"когда": "после сна", "что": "Душ", "источник": "base"},
    ]
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("ALTER TABLE gm_heroes ADD COLUMN habits TEXT DEFAULT '[]'")
        db.execute(
            "UPDATE gm_heroes SET habits=? WHERE name='Kai'", (json.dumps(habits),)
        )
        db.execute("UPDATE gm_heroes SET habits='bad' WHERE party_key='other'")
    before = source.read_bytes()
    assert transfer(source, dest, "p", "bay")["hero_habits"] == 0
    preview = transfer(source, dest, "p", "bay", with_habits=True)
    assert preview["hero_habits"] == 3 and preview["skipped_habits"] == 2
    assert not dest.exists()
    transfer(source, dest, "p", "bay", with_habits=True, apply=True)
    assert source.read_bytes() == before
    gm = GameMaster()
    gm.setup(SimpleNamespace(store=Store(dest)))
    try:

        def play(line, who="Kai"):
            revision = gm._read("bay")["turn"]
            answer = json.loads(gm._resolve_turn("bay", line, revision, hero=who))
            assert "error" not in answer, answer.get("error")
            return answer["last"]

        state = gm._read("bay")
        assert "private" not in json.dumps(state)
        assert not state.get("habits")
        assert [h["on"] for h in state["heroes"]["Kai"]["habits"]] == [
            False,
            True,
            True,
        ]
        assert "Поклон" not in play("meet Ivan|Post")
        assert "Поклон" in play("meet Мансур|Road")
        play("wait 24", "Iris")
        rows = gm._read("bay")["heroes"]["Kai"]["habits"]
        assert [(x["what"], x["index"]) for x in rows] == [("Завтрак", 0), ("Душ", 1)]
        result = play("rest 6")
        assert "Душ" in result and "Завтрак" not in result
    finally:
        gm.db.close()


@pytest.mark.parametrize(
    "bad", [{"вкл": "false"}, {"когда": "never"}, {"до": -1}, {"что": "x\ny"}]
)
def test_invalid_habit_blocks_only_explicit_habit_import(tmp_path, bad):
    source = prepare(tmp_path)
    target = tmp_path / "dest.db"
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("ALTER TABLE gm_heroes ADD COLUMN habits TEXT DEFAULT '[]'")
        db.execute(
            "UPDATE gm_heroes SET habits=? WHERE name='Kai'",
            (json.dumps([{"когда": "дома", "что": "Чай", **bad}]),),
        )
    with pytest.raises(ValueError):
        transfer(source, target, "p", "bay", with_habits=True, apply=True)
    assert not target.exists()
    assert transfer(source, target, "p", "bay", apply=True)["applied"]


def _homes(source, homes, bills):
    ledger = {"жильё": homes, "расходы": bills, "жильё_события": {"Iris": 3080}}
    with closing(sqlite3.connect(source)) as db, db:
        db.execute(
            "UPDATE gm_parties SET world=? WHERE party_key='p'", (json.dumps(ledger),)
        )


def test_imported_lease_charges_at_original_interval_and_restores_rooms(tmp_path):
    from types import SimpleNamespace

    from ely.core.store import Store
    from plugins.gm.plugin import GameMaster

    source = prepare(tmp_path)
    dest = tmp_path / "public.db"
    homes = {
        "Iris": {
            "место": "Dock",
            "плата": 12,
            "вид": "аренда",
            "период аренды": 30,
            "подлокации": ["Hall", "Study"],
            "комнаты": ["студия"],
            "тайники": {"secret": "private marker"},
        },
        "Kai": {"где": "Inn", "вид": "своё", "класс": 2, "район": "центр"},
        "Neighbour": {"место": "private cottage", "вид": "своё"},
    }
    bills = [
        {"система": "жильё", "кто": "Iris", "сумма": 12, "раз в": 30, "следующий": 4},
        {"кто": "Kai", "что": "other", "сумма": 20},
    ]
    _homes(source, homes, bills)
    original = source.read_bytes()
    assert transfer(source, dest, "p", "bay")["homes"] == 0
    report = transfer(source, dest, "p", "bay", with_housing=True)
    assert report["homes"] == 2 and report["rental_bills"] == 1
    assert report["skipped_hiding_places"] == 1 and not dest.exists()
    assert "private" not in json.dumps(report)
    transfer(source, dest, "p", "bay", apply=True, with_housing=True)
    assert source.read_bytes() == original
    store = Store(dest)
    try:
        gm = GameMaster()
        gm.setup(SimpleNamespace(store=store))
        raw = gm.gm_state("bay")
        assert "private marker" not in raw and "private cottage" not in raw
        s = json.loads(raw)
        assert s["home"]["due"] == 4 and s["home"]["event_at"] == 3080
        assert set(s["home"]["rooms"]) == {"Hall", "Study", "студия"}
        panel = gm.panel_view(s, s)["residence"]
        assert "30" in panel["summary"] and "12" in panel["summary"]
        move = gm.panel_command(
            "bay",
            "home_move",
            {"hero": "Iris", "section": "r1", "choice": "stash:wire"},
        )
        stored = json.loads(gm.gm_act("bay", move, 0))
        assert stored["home"]["rooms"]["Study"]["wire"] == 1
        due = json.loads(gm.gm_act("bay", "wait 24", 1))
        assert due["coins"] == 30 and due["home"]["due"] == 34
        assert due["heroes"]["Kai"]["coins"] == 3
        assert not due["heroes"]["Kai"].get("debt")
        assert json.loads(gm.gm_act("bay", "wait 1m", 2))["coins"] == 30
    finally:
        store.db.close()


@pytest.mark.parametrize(
    "invalid",
    [
        {"плата": -3},
        {"плата": True},
        {"период аренды": 0},
        {"подлокации": "Closet"},
        {"подлокации": ["A", "a"]},
        {"комнаты": ["Hall|wire"]},
        {"вид": "?"},
        {"класс": 99},
    ],
)
def test_invalid_home_blocks_only_requested_housing_import(tmp_path, invalid):
    source = prepare(tmp_path)
    dest = tmp_path / "public.db"
    _homes(
        source, {"Iris": {"место": "Dock", "вид": "аренда", "плата": 10} | invalid}, []
    )
    assert transfer(source, dest, "p", "bay")["homes"] == 0
    with pytest.raises(ValueError):
        transfer(source, dest, "p", "bay", apply=True, with_housing=True)
    assert not dest.exists()


def test_legacy_lease_uses_only_an_unambiguous_payment(tmp_path):
    source = prepare(tmp_path)
    dest = tmp_path / "public.db"
    row = {"место": "Inn", "вид": "аренда", "класс": 3, "район": "центр"}
    bill = {"что": "Аренда: Inn", "сумма": 2700, "раз в": 7, "следующий": 7}
    _homes(source, {"Iris": row}, [bill])
    transfer(source, dest, "p", "bay", with_housing=True, apply=True)
    with closing(sqlite3.connect(dest)) as db:
        s = json.loads(db.execute("SELECT world FROM gm_campaign").fetchone()[0])
        assert s["home"]["weekly"] == 2700 and s["home"]["due"] == 7
    _homes(source, {"Iris": row}, [bill, bill])
    with pytest.raises(ValueError):
        transfer(source, dest, "p", "next", with_housing=True, apply=True)
    with closing(sqlite3.connect(dest)) as db:
        assert db.execute("SELECT count(*) FROM gm_campaign").fetchone()[0] == 1


@pytest.mark.parametrize("case", ["no-price", "two-owners", "duplicate", "bad-day", "bad-interval", "bad-owner-bill", "bad-flag"])
def test_housing_rejects_uncertain_or_invalid_charges_before_writing(tmp_path, case):
    source = prepare(tmp_path)
    dest = tmp_path / "public.db"
    row = {"место": "Dock", "вид": "аренда"}
    homes = {"Iris": row}
    bill = {"что": "Аренда: Dock", "сумма": 10, "раз в": 7, "следующий": 10}
    bills = [bill]
    if case == "no-price":
        bills = []
    elif case == "two-owners":
        homes["Kai"] = row
    elif case == "duplicate":
        bills.append({"кто": "Iris", "система": "жильё", "сумма": 19})
    elif case == "bad-day":
        bill["следующий"] = False
    elif case == "bad-interval":
        bill["раз в"] = -1
    elif case == "bad-owner-bill":
        row["вид"] = "своя"
    _homes(source, homes, bills)
    with pytest.raises(ValueError):
        transfer(
            source,
            dest,
            "p",
            "bay",
            with_housing=1 if case == "bad-flag" else True,
            apply=True,
        )
    assert not dest.exists()


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_transfer_preserves_named_bills_and_localizes_standard_rooms(tmp_path, lang):
    import tomllib
    from pathlib import Path
    from types import SimpleNamespace

    from ely.core.store import Store
    from plugins.gm import housing
    from plugins.gm.campaigns import Party
    from plugins.gm.plugin import GameMaster

    source = prepare(tmp_path)
    dest = tmp_path / "public.db"
    _homes(
        source,
        {
            "Iris": {"место": "Dock", "класс": 1, "плата": 1, "с": 3230},
            "Kai": {"место": "Dock", "вид": "общежитие", "подлокации": ["Каморка"]},
        },
        [{"система": "жильё", "кто": "Iris", "сумма": 9, "раз в": 2, "следующий": 2}],
    )
    transfer(source, dest, "p", "bay", with_housing=True, apply=True)
    with Path(housing.__file__).with_name("voices.toml").open("rb") as stream:
        lines = tomllib.load(stream)[lang]
    store = Store(dest)
    try:
        gm = GameMaster()
        gm.setup(SimpleNamespace(store=store))
        s = json.loads(gm.gm_state("bay"))
        assert s["home"]["event_at"] == 3230
        card = housing.card(Party(s), lines)
        assert card["groups"][1]["title"] == lines["residence"]["rooms"][0]
        assert lines["residence"]["interval"].format(cost=9, days=2) in card["summary"]
        kai = housing.card(Party(json.loads(gm.actor_state("bay", "Kai"))), lines)
        assert kai["groups"][1]["title"] == "Каморка"
        assert lines["residence"]["free"] in kai["summary"]
        day4 = json.loads(gm.gm_act("bay", "wait 24", 0))
        assert day4["coins"] == 24 and day4["home"]["due"] == 6
        assert day4["heroes"]["Kai"]["coins"] == 3
        assert json.loads(gm.gm_act("bay", "wait 24", 1))["coins"] == 24
    finally:
        store.db.close()


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_imported_room_reopens_at_home_and_keeps_its_map_and_storage(tmp_path, lang):
    from types import SimpleNamespace

    from ely.core.store import Store
    from plugins.gm import hero_habits, housing, roads, wardrobe
    from plugins.gm.plugin import GameMaster

    source = prepare(tmp_path)
    target = tmp_path / "homes.db"
    _homes(
        source,
        {
            "Iris": {
                "место": "Loft",
                "вид": "своя",
                "подлокации": ["Study", "Kitchen"],
                "комнаты": ["Studio"],
                "тайники": {"note": "private-room-note"},
            },
            "Kai": {"место": "Inn", "вид": "своё", "подлокации": ["Suite"]},
        },
        [],
    )
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("UPDATE gm_parties SET here='Study' WHERE party_key='p'")
        db.execute("ALTER TABLE gm_places ADD COLUMN about TEXT DEFAULT ''")
        db.executemany(
            "INSERT INTO gm_places VALUES('p',?,?,?,?)",
            [
                ("Study", '["Porch"]', 1, "Blue door"),
                ("Kitchen", "[]", 0, "Tiles"),
                ("Loft", '["Dock"]', 1, "Apartment"),
                ("Loft · Studio", "[]", 0, "Gallery"),
            ],
        )
    before = source.read_bytes()
    report = transfer(source, target, "p", "bay", with_housing=True)
    assert not target.exists()
    assert report["skipped_hiding_places"] == 1
    transfer(source, target, "p", "bay", with_housing=True, apply=True)
    assert source.read_bytes() == before
    game = GameMaster()
    store = Store(target)
    try:
        game.setup(SimpleNamespace(store=store, cfg=SimpleNamespace(locale=lang)))
        s = json.loads(game.gm_state("bay"))
        assert s["location"] == "Study" and housing.contains(s["home"], "Study")
        assert "private-room-note" not in json.dumps(s)
        assert wardrobe.near(s) and hero_habits.at_home(s, "Study")
        assert not wardrobe.near(json.loads(game.actor_state("bay", "Kai")))
        assert s["map"]["Study"]["about"] == "Blue door"
        assert s["map"]["Study"]["exits"] == ["Porch", "Loft"]
        assert s["map"]["Loft · Studio"]["about"] == "Gallery"
        assert s["home"]["floor"]["Studio"] != "Loft · Studio"
        assert s["heroes"]["Kai"]["home"]["floor"] == {"Suite": "Suite"}
        assert roads.paths(s)["Inn"][0] == ["Loft", "Dock", "Inn"]
        assert "Kitchen" in roads.paths(s)
        assert report["linked_rooms"] == 4
        move = game.panel_command(
            "bay", "home_move", {"hero": "Iris", "section": "r1", "choice": "enter"}
        )
        moved = json.loads(game.gm_act("bay", move, 0))
        assert (
            moved["location"] == "Kitchen"
            and moved["minute"] == 20
            and moved["coins"] == 42
        )
        assert (
            json.loads(game.gm_act("bay", "stash Kitchen|wire", 1))["bag"]["wire"] == 1
        )
    finally:
        store.db.close()

    store = Store(target)
    try:
        game = GameMaster()
        game.setup(SimpleNamespace(store=store, cfg=SimpleNamespace(locale=lang)))
        s = json.loads(game.gm_state("bay"))
        assert s["home"]["rooms"]["Kitchen"] == {"wire": 1}
        assert (
            json.loads(game.gm_act("bay", "take Kitchen|wire", 2))["bag"]["wire"] == 2
        )
        returned = json.loads(game.gm_act("bay", "travel Study", 3))
        assert returned["location"] == "Study" and wardrobe.near(returned)
    finally:
        store.db.close()


@pytest.mark.parametrize(
    "conflict", ["root", "two_homes", "two_spellings", "too_many_exits"]
)
def test_import_checks_home_addresses_before_writing(tmp_path, conflict):
    source = prepare(tmp_path)
    dest = tmp_path / "target.db"
    rooms = ["Study"]
    other = {"место": "Inn", "вид": "своё", "подлокации": ["Suite"]}
    if conflict == "root":
        rooms.append("INN")
    elif conflict == "two_homes":
        other["подлокации"] = ["study"]
    else:
        with closing(sqlite3.connect(source)) as db, db:
            if conflict == "two_spellings":
                db.executemany(
                    "INSERT INTO gm_places VALUES('p',?,'[]',0)",
                    [("Study",), ("STUDY",)],
                )
            else:
                db.execute(
                    "UPDATE gm_places SET ways=?",
                    (json.dumps([f"P{i}" for i in range(32)]),),
                )
    _homes(
        source,
        {
            "Iris": {"место": "Dock", "вид": "своё", "подлокации": rooms},
            "Kai": other,
        },
        [],
    )
    assert transfer(source, dest, "p", "bay")["linked_rooms"] == 0
    with pytest.raises(ValueError):
        transfer(source, dest, "p", "bay", apply=True, with_housing=True)
    assert not dest.exists()


def test_import_respects_existing_addresses_and_shared_homes(tmp_path):
    source = prepare(tmp_path)
    dest = tmp_path / "public.db"
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("UPDATE gm_parties SET here='Library' WHERE party_key='p'")
        db.execute("INSERT INTO gm_places VALUES('p','Library','[\"Dock\"]',1)")
        db.execute("INSERT INTO gm_places VALUES('p','Inn','[\"Inn · Loft\"]',0)")
    _homes(
        source,
        {
            "Iris": {"место": "dock", "вид": "своё", "подлокации": ["Library"]},
            "Kai": {"место": "Dock", "вид": "у родных", "подлокации": ["library"]},
        },
        [],
    )
    report = transfer(source, dest, "p", "bay", with_housing=True, apply=True)
    with closing(sqlite3.connect(dest)) as db:
        state = json.loads(db.execute("SELECT world FROM gm_campaign").fetchone()[0])
    assert report["linked_rooms"] == 2
    assert state["home"]["place"] == "Dock"
    assert state["heroes"]["Kai"]["home"]["floor"] == {"library": "Library"}
    assert state["map"]["Library"]["exits"] == ["Dock"]
    assert state["map"]["Dock"]["exits"] == ["Inn", "Library"]
    assert "library" not in state["map"] and "dock" not in state["map"]


def test_home_plan_does_not_capture_an_unvisited_exit_or_another_room(tmp_path):
    source = prepare(tmp_path)
    dest = tmp_path / "public.db"
    with closing(sqlite3.connect(source)) as db, db:
        db.execute(
            "UPDATE gm_places SET ways=? WHERE name='Dock'",
            (json.dumps(["Inn · Loft"]),),
        )
    _homes(
        source,
        {
            "Iris": {"место": "Inn", "вид": "своё", "комнаты": ["Loft", "Studio"]},
            "Kai": {"место": "Dock", "вид": "своё", "подлокации": ["Inn · Studio"]},
        },
        [],
    )
    transfer(source, dest, "p", "bay", with_housing=True, apply=True)
    with closing(sqlite3.connect(dest)) as db:
        state = json.loads(db.execute("SELECT world FROM gm_campaign").fetchone()[0])
    assert set(state["home"]["floor"].values()).isdisjoint(
        {"Inn · Loft", "Inn · Studio"}
    )
    assert "Inn" not in state["map"]["Inn · Studio"]["exits"]


def test_floor_and_facility_can_refer_to_the_same_room_without_changing_billing(tmp_path):
    source = prepare(tmp_path)
    target = tmp_path / "public.db"
    _homes(
        source,
        {
            "Iris": {
                "место": "dock",
                "подлокации": ["Студия", "Hall"],
                "комнаты": ["студия"],
                "вид": "аренда",
            }
        },
        [{"что": "Аренда: dock", "сумма": 45, "раз в": 7, "следующий": 11}],
    )
    report = transfer(source, target, "p", "bay", with_housing=True, apply=True)
    assert report["linked_rooms"] == 2
    with closing(sqlite3.connect(target)) as db:
        state = json.loads(db.execute("SELECT world FROM gm_campaign").fetchone()[0])
    assert state["home"]["place"] == "Dock"
    assert state["home"]["floor"] == {"Студия": "Студия", "Hall": "Hall"}
    assert state["home"]["weekly"] == 45 and state["home"]["due"] == 11


@pytest.mark.parametrize(
    "setting,here,world",
    [("", "Dock", "Dock"), ("", "", "Light"), ("Sea", "Dock", "Sea")],
)
def test_import_keeps_missing_story_empty(tmp_path, setting, here, world):
    source = prepare(tmp_path)
    with closing(sqlite3.connect(source)) as db, db:
        db.execute(
            "UPDATE gm_parties SET story='',setting=?,here=?,tone=''", (setting, here)
        )
    target = tmp_path / "profile.db"
    transfer(source, target, "p", "bay", apply=True)
    with closing(sqlite3.connect(target)) as db:
        state = json.loads(db.execute("SELECT world FROM gm_campaign").fetchone()[0])
    assert state["world"] == world
    assert state["location"] == (here or world)
    assert state["premise"] == state["tone"] == ""
    assert not state["ledger"].get("хроника")
    assert not state["ledger"].get("эпизод")


def test_import_scene_only_after_review(tmp_path):
    source = prepare(tmp_path)
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("ALTER TABLE gm_parties ADD COLUMN scene TEXT DEFAULT ''")
        db.execute(
            "UPDATE gm_parties SET world='{}',scene=?",
            ("Fog lifts.\nThe courier returns.",),
        )
        db.execute("ALTER TABLE gm_places ADD COLUMN about TEXT DEFAULT ''")
        db.execute("UPDATE gm_places SET about='Blue cranes'")
        db.execute(
            "INSERT INTO gm_parties(party_key,scene) VALUES ('other','Hidden city')"
        )
    original = source.read_bytes()
    for review in (False, True):
        dest = tmp_path / f"save-{review}.db"
        report = transfer(source, dest, "p", "bay", with_story=True, with_scene=review)
        assert not dest.exists()
        assert report["scene"] is review
        transfer(
            source, dest, "p", "bay", apply=True, with_story=True, with_scene=review
        )
        with closing(sqlite3.connect(dest)) as db:
            raw = db.execute("SELECT world FROM gm_campaign").fetchone()[0]
        state = json.loads(raw)
        assert state["premise"] == "Rescue"
        assert "Hidden city" not in raw
        assert ("Fog lifts." in raw) is review
        assert "Blue cranes" in raw
        if review:
            assert state["last"] == "Fog lifts. The courier returns."
    assert source.read_bytes() == original


def test_oversize_scene_cannot_partially_import(tmp_path):
    source = prepare(tmp_path)
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("ALTER TABLE gm_parties ADD COLUMN scene TEXT DEFAULT ''")
        db.execute("UPDATE gm_parties SET world='{}',scene=?", ("X" * 4097,))
    target = tmp_path / "save.db"
    with pytest.raises(ValueError):
        transfer(source, target, "p", "bay", apply=True, with_scene=True)
    assert not target.exists()
    transfer(source, target, "p", "bay", apply=True)


def test_reviewed_concept_only_fills_a_missing_premise(tmp_path):
    source = prepare(tmp_path)
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("ALTER TABLE gm_parties ADD COLUMN concept TEXT DEFAULT ''")
        db.execute("UPDATE gm_parties SET story='',world='{}',concept=?", ("Light\n  the beacon.",))
        db.execute("INSERT INTO gm_parties(party_key,concept) VALUES('other','Wrong table')")
    original = source.read_bytes()
    for review in (False, True):
        dest = tmp_path / f"old-{review}.db"
        options = {"with_story": True, "with_concept": review}
        preview = transfer(source, dest, "p", "bay", **options)
        assert not dest.exists()
        assert preview["used_concept"] is review
        assert "beacon" not in str(preview)
        transfer(source, dest, "p", "bay", apply=True, **options)
        with closing(sqlite3.connect(dest)) as db:
            raw = db.execute("SELECT world FROM gm_campaign").fetchone()[0]
        assert "Wrong table" not in raw
        assert json.loads(raw)["premise"] == ("Light the beacon." if review else "")
    assert source.read_bytes() == original


def test_explicit_multiline_canon_wins_over_legacy_concept(tmp_path):
    source = prepare(tmp_path)
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("ALTER TABLE gm_parties ADD COLUMN concept TEXT DEFAULT 'private draft'")
        db.execute("UPDATE gm_parties SET setting=?,story=?", ("The\r\nBay", "Save\tthe pilot."))
    dest = tmp_path / "canon.db"
    assert not transfer(source, dest, "p", "bay", apply=True, with_concept=True)["used_concept"]
    with closing(sqlite3.connect(dest)) as db:
        raw = db.execute("SELECT world FROM gm_campaign").fetchone()[0]
    assert "private draft" not in raw
    state = json.loads(raw)
    assert (state["world"], state["premise"]) == ("The Bay", "Save the pilot.")


@pytest.mark.parametrize("bad", ["z" * 1601, "first\x00second", b"binary"])
def test_bad_concept_is_never_imported_partially(tmp_path, bad):
    source = prepare(tmp_path)
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("ALTER TABLE gm_parties ADD COLUMN concept TEXT")
        db.execute("UPDATE gm_parties SET story='',concept=?", (bad,))
    dest = tmp_path / "save.db"
    for choice in (True, "yes", 1):
        with pytest.raises(ValueError):
            transfer(source, dest, "p", "bay", apply=True, with_concept=choice)
        assert not dest.exists()
    transfer(source, dest, "p", "bay", apply=True)
