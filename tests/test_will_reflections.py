"""A diary paragraph, an intention and a lasting disposition have separate roles."""

import pytest

from plugins.will.diary import parse, trait_of

BODY = "Сегодня оставила первый дубль. В нём слышно дыхание перед припевом."
PLAN = "сравнить дубли"
VIEW = "Я предпочитаю живые записи"


@pytest.mark.parametrize("separator", ["\n", "\r\n", "\n\n"])
@pytest.mark.parametrize("empty", ["Во мне:", "Во мне —", "**Во мне**:", "Во мне:  "])
def test_empty_trait_cannot_absorb_a_plan(empty, separator):
    answer = separator.join([BODY, empty, "Завтра хочу: " + PLAN])
    assert trait_of(answer) == ""
    assert parse(answer) == (BODY, [PLAN])


@pytest.mark.parametrize("empty", ["Завтра хочу:", "**Завтра хочу:**", "Завтра хочу —"])
def test_empty_plan_cannot_promote_diary_prose(empty):
    answer = f"{empty}\n{BODY}\nВо мне: {VIEW}."
    assert parse(answer) == (BODY, [])
    assert trait_of(answer) == VIEW


@pytest.mark.parametrize("label", ["Во мне:", "Завтра хочу:"])
def test_empty_label_does_not_consume_following_paragraph(label):
    text = f"{BODY}\n{label}\n\nЭтот абзац остаётся в дневнике."
    body, wants = parse(text)
    assert body.splitlines()[0] == BODY
    assert body.splitlines()[-1] == "Этот абзац остаётся в дневнике."
    assert not wants and not trait_of(text)


@pytest.mark.parametrize("template", ["{}:", "**{}**:", "**{}:**", "- **{}:**", "* {} —"])
def test_formatted_labels_and_two_intentions(template):
    plans = template.format("Завтра хочу") + " " + PLAN + "; записать вокал; пересвести припев"
    trait = template.format("Во мне") + " " + VIEW + "."
    answer = "\n".join([BODY, plans, trait])
    assert parse(answer) == (BODY, [PLAN, "записать вокал"])
    assert trait_of(answer) == VIEW


@pytest.mark.parametrize("absent", ["Нет.", "НИЧЕГО", "—", "**—**", "–", "  "])
def test_placeholders_are_not_observations(absent):
    assert not trait_of("Во мне: " + absent)


def test_conflicting_fields_cannot_establish_a_trait():
    answer = BODY + "\nВо мне: " + VIEW + ".\nВо мне: Я не предпочитаю живые записи."
    assert trait_of(answer) == ""
    assert parse(answer) == (BODY, [])


def test_repeated_intentions_do_not_create_identical_tasks():
    answer = f"{BODY}\nЗавтра хочу: {PLAN}.\nЗавтра хочу: {PLAN}; записать вокал."
    assert parse(answer) == (BODY, [PLAN, "записать вокал"])


def test_quote_and_emphasis_in_prose_are_not_fields():
    answer = 'Я написала «Во мне: —».\n\n**Завтра хочу** послушать это снова.'
    assert parse(answer) == (answer, [])
    assert trait_of(answer) == ""


@pytest.fixture
def reflections(tmp_path):
    import logging
    from types import SimpleNamespace

    from ely.core.store import Store
    from plugins.will.plugin import WillPlugin

    store = Store(tmp_path / "reflections.sqlite")
    try:
        kept = []

        def keep(text, origin, *, evidence):
            kept.append((text, origin))
            return 1

        plugin = SimpleNamespace(instance=SimpleNamespace(keep=keep))
        will = WillPlugin()
        will.setup(SimpleNamespace(cfg=SimpleNamespace(paths=SimpleNamespace(home=tmp_path), will={}),
                                   log=logging.getLogger("will-reflections")))
        will.app = SimpleNamespace(store=store, registry=SimpleNamespace(plugins={"traits": plugin}))
        yield will, store, kept
    finally:
        store.db.close()


def note(will, day, **changes):
    proof = {"source": "diary", "event": "Выбор дубля", "reflection": BODY + "\nВо мне: " + VIEW}
    will._keep_trait(VIEW, day, evidence={**proof, **changes})


@pytest.mark.parametrize("changes", [
    {"event": "  "}, {"reflection": ""}, {"reflection": "Во мне: " + PLAN},
    {"source": "benchmark"}, {"source": "selfdev"}, {"source": "eval"},
    {"source": "autonomy"}, {"source": "a/b"}, {"source": None},
])
def test_ineligible_diary_entries_cannot_supply_the_first_two_days(reflections, changes):
    will, store, kept = reflections
    for day in ["2026-12-01", "2026-12-02"]:
        note(will, day, **changes)
    assert not store.candidates("will", "self_trait")
    for day in ["2026-12-03", "2026-12-03", "2026-12-04"]:
        note(will, day)
        assert not kept
    note(will, "2026-12-05")
    assert kept == [(VIEW, "дневник 2026-12-05")]


@pytest.mark.parametrize("damage", [
    "status='rejected'", "status='pending'", "status='self_note'",
    "source_session='other:' || id", "source_session=NULL",
    "text=text || ' с другим смыслом'",
    "text=replace(text,'2026-12-0','2027-12-0')",
])
def test_only_matching_dated_rows_participate_in_a_decision(reflections, damage):
    will, store, kept = reflections
    for day in ["2026-12-01", "2026-12-02"]:
        note(will, day)
    store.db.execute("UPDATE fact_candidates SET " + damage)
    store.db.commit()
    before = list(store.db.execute("SELECT * FROM fact_candidates ORDER BY id"))
    for day in ["2026-12-03", "2026-12-04"]:
        note(will, day)
        assert not kept
    note(will, "2026-12-05")
    assert kept == [(VIEW, "дневник 2026-12-05")]
    assert len(store.candidates("will", "self_trait_done")) == 3
    assert list(store.db.execute("SELECT * FROM fact_candidates ORDER BY id LIMIT 2")) == before


@pytest.mark.parametrize("day", ["", "2026-02-29", "2026-12-2", "20261201", "today"])
def test_non_calendar_dates_are_not_extra_days(reflections, day):
    will, store, kept = reflections
    note(will, day)
    assert not store.candidates("will", "self_trait")
    assert not kept


def test_completed_evidence_stays_closed_after_repetition(reflections):
    will, store, kept = reflections
    for day in ["2028-02-28", "2028-02-29", "2028-03-01", "2028-03-02", "2028-03-03"]:
        note(will, day)
    assert kept == [(VIEW, "дневник 2028-03-01")]
    assert len(store.candidates("will", "self_trait_done")) == 3
    assert not store.candidates("will", "self_trait")


def test_skipped_insert_cannot_substitute_a_different_day(reflections):
    will, store, kept = reflections
    note(will, "2026-12-01")
    note(will, "2026-12-02")
    store.db.execute("""CREATE TEMP TRIGGER no_insert BEFORE INSERT ON fact_candidates
                        BEGIN SELECT RAISE(IGNORE); END""")
    note(will, "2026-12-03")
    assert not kept
    store.db.execute("DROP TRIGGER no_insert")
    note(will, "2026-12-03")
    assert kept == [(VIEW, "дневник 2026-12-03")]


def test_distinct_diary_days_may_be_restored_out_of_order(reflections):
    will, _, kept = reflections
    for day in ["2026-03-08", "2026-03-05", "2026-03-06"]:
        note(will, day)
    assert kept == [(VIEW, "дневник 2026-03-06")]


@pytest.mark.parametrize("broken", [
    b'"not an entry"', b"null", b"[]", b'{"day":"2026-12-02"}',
    b'{"day":"2026-12-02","text":42}', b'{"day":"2026-12-02","text":"   "}',
    b'{"day":"2026-12-02","text":"x","at":"broken"}',
    b'{"day":"2026-12-02","text":"x","at":1e999}',
    b'{"day":"2026-12-02","text":"\\ud800"}',
    b'{"day":"2026-12-02","text":"\xd0', b"[" * 2000, b'{"day":',
])
def test_bad_diary_row_cannot_hide_a_valid_entry_or_claim_an_evening(tmp_path, broken):
    from plugins.will.diary import Diary

    diary = Diary(tmp_path)
    item = diary.record("2026-12-01", BODY, [PLAN])
    with diary.path.open("ab") as stream:
        stream.write(broken + b"\n")
    original = diary.path.read_bytes()
    again = Diary(tmp_path)
    assert not again.written("2026-12-02")
    assert again.written(item["day"])
    assert again.last() == item
    recent = again.record("2026-12-03", BODY, [], "joy")
    assert again.entries(limit=2) == [recent, item]
    assert again.path.read_bytes().startswith(original)


def test_diary_preserves_unicode_prose_and_older_dates_outside_the_panel(tmp_path):
    from plugins.will.diary import Diary

    diary = Diary(tmp_path)
    first = diary.record("2026-12-07", "Слушала\u2028припев\u2029ещё раз", ["сравнить\x85дубли"])
    assert diary.last() == first
    for i in range(1, 7):
        diary.record(f"2026-12-{i:02}", BODY, [])
    assert diary.written("2026-12-07")
    assert diary.entries(0) == []
    assert diary.entries(1)[0]["day"] == "2026-12-06"


@pytest.mark.parametrize("tail", [b"", b'\n{"day":"2026-12-02","text":"', b'\n{"text":"\xe2\x80', b"\r"])
def test_diary_append_after_interrupted_line_keeps_both_days(tmp_path, tail):
    from plugins.will.diary import Diary

    diary = Diary(tmp_path)
    first = diary.record("2026-12-01", BODY, [PLAN])
    old = diary.path.read_bytes()[:-1] + tail
    diary.path.write_bytes(old)
    fresh = Diary(tmp_path).record("2026-12-03", "Переслушала и выбрала дубль", [], "радость")
    assert Diary(tmp_path).entries() == [fresh, first]
    saved = diary.path.read_bytes()
    assert saved.startswith(old + b"\n") and saved.endswith(b"\n")
    # A normal append needs no blank separator.
    Diary(tmp_path).record("2026-12-04", "В следующий раз запишу акустическую версию", [])
    assert not diary.path.read_bytes()[len(saved):].startswith(b"\n")


@pytest.mark.parametrize("unsafe", [b'"wants":["\\udcff"]', b'"mood":NaN', b'"extra":1e999'])
def test_damaged_optional_fields_do_not_break_journal_panel(reflections, unsafe):
    import json

    will, _, _ = reflections
    entry = will.diary.record("2026-12-01", BODY, [PLAN])
    with will.diary.path.open("ab") as stream:
        stream.write(b'{"day":"2026-12-02","text":"x",' + unsafe + b'}\n')
        stream.write(b'{"day":"2026-12-03","text":"legacy"}\r\n')
    panel = will.panel()
    encoded = json.dumps(panel, ensure_ascii=False, allow_nan=False).encode("utf-8")
    assert json.loads(encoded)["diary"] == [{"day": "2026-12-03", "text": "legacy"}, entry]


@pytest.mark.parametrize("broken", [
    b'{"title":"unfinished', b'{"title":"\xff"}', b'{"title":"\\udcff"}',
    b'{"title":{"notes":"private"}}', b'{"world":["private"]}', b"[" * 2000 + b"]" * 2000,
    b'{"title":"   "}', b'{"title":0}', b"null",
])
def test_unreadable_campaign_does_not_block_the_evening(reflections, broken):
    from plugins.will.diary import campaign_totals, day_bounds, material

    will, store, _ = reflections
    day = "2026-12-02"
    start, end = day_bounds(day)
    db = store.db
    db.execute("CREATE TABLE gm_campaign(scope, campaign, revision, world)")
    db.execute("CREATE TABLE gm_activity(scope, campaign, revision, ts)")
    for scope, game, raw in [
        ("default", "bay", broken), ("default", "rail", b'{"title":"Station"}'),
        ("default", "old", b'{"world":"Island"}'), ("guest", "bay", b'{"title":"private"}'),
    ]:
        db.execute("INSERT INTO gm_campaign VALUES(?,?,1,CAST(? AS TEXT))", (scope, game, raw))
        db.execute("INSERT INTO gm_activity VALUES(?,?,1,?)", (scope, game, start + 1))
    db.execute("INSERT INTO gm_activity VALUES('default','rail',2,?)", (start + 2,))
    db.execute("INSERT INTO gm_activity VALUES('default','rail',3,?)", (end,))
    counts = campaign_totals(store, ["default"], start, end)
    assert dict(counts) == {"Station": 2, "Island": 1, "bay": 1}
    assert tuple(counts[0]) == ("Station", 2)
    summary = material(store, will.mood, day, ["default"])
    assert "private" not in summary and "«Station» · 2" in summary and "«bay» · 1" in summary
    assert db.execute("SELECT CAST(world AS BLOB) FROM gm_campaign "
                      "WHERE scope='default' AND campaign='bay'").fetchone()[0] == broken
    db.execute("""UPDATE gm_campaign SET world='{"title":"Harbour"}'
                  WHERE scope='default' AND campaign='bay'""")
    assert "«Harbour» · 1" in material(store, will.mood, day, ["default"])
