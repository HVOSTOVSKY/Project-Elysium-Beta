"""test suggest."""
DAY = 86400.0
NOW = 1_800_000_000.0


def game(name, engine, root=None):
    return {"name": name, "engine": engine, "label": engine, "root": root or f"/g/{name}"}


def session(name, days_ago, minutes):
    started = NOW - days_ago * DAY
    return {"root": f"/g/{name}", "name": name, "state": "ended", "started": started,
            "finished": started + minutes * 60, "duration_seconds": minutes * 60}


def note(name, days_ago, text):
    return {"name": name, "root": f"/g/{name}", "created": NOW - days_ago * DAY, "text": text}


GAMES = [game("Долгий Путь", "unreal"), game("Новелла", "renpy"), game("Свежая", "rpgmaker-mz"),
         game("Забытая", "unity")]
SESS = [session("Долгий Путь", 2, 90), session("Долгий Путь", 4, 110), session("Новелла", 1, 25),
        session("Новелла", 3, 30), session("Забытая", 80, 60), session("Забытая", 85, 70)]
NOTES = [note("Новелла", 1, "Остановилась на выборе в главе 3"), note("Долгий Путь", 2, "Босс на мосту")]


def test_continue_first_with_last_note():
    from gamesmith.suggest import suggest
    rows = suggest(GAMES, SESS, NOTES, now=NOW)
    assert rows[0]["kind"] == "continue"
    first = {r["name"]: r for r in rows}
    assert "главе 3" in first["Новелла"]["why"] and "Босс на мосту" in first["Долгий Путь"]["why"]
    assert first["Свежая"]["kind"] == "new" and first["Забытая"]["kind"] == "return"


def test_free_time_prefers_games_that_fit():
    from gamesmith.suggest import suggest
    rows = suggest(GAMES, SESS, NOTES, minutes=35, now=NOW)
    assert rows[0]["name"] == "Новелла", rows
    long = next(r for r in rows if r["name"] == "Долгий Путь")
    assert "обычно" in long["why"] and long["fits"] is False


def test_mood_steers_by_engine():
    from gamesmith.suggest import suggest
    calm = suggest(GAMES, SESS, NOTES, mood="хочу что-то спокойное, почитать историю", now=NOW)
    assert calm[0]["name"] == "Новелла"
    drive = suggest(GAMES, [], [], mood="хочется экшена и драйва", now=NOW)
    assert drive[0]["engine"] in ("unreal", "unity"), drive


def test_cli_suggest_is_json(capsys):
    import json

    from gamesmith.cli import main
    assert main(["library", "--suggest", "--minutes", "30", "--mood", "спокойное"]) == 0
    assert isinstance(json.loads(capsys.readouterr().out), list)
