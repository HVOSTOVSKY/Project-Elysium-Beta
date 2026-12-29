"""test cards."""
from gamesmith import cards


def steam_cache(tmp_path, appid):
    base = tmp_path / "Steam" / "appcache" / "librarycache" / appid
    (base / "aa").mkdir(parents=True)
    (base / "bb").mkdir()
    (base / "aa" / "library_capsule.jpg").write_bytes(b"c")
    (base / "bb" / "library_hero.jpg").write_bytes(b"h")
    (base / "logo.png").write_bytes(b"l")
    return tmp_path / "Steam"


def test_steam_art_found_in_hashed_folders(tmp_path):
    root = steam_cache(tmp_path, "427410")
    art = cards.steam_art("427410", [str(root)])
    assert art["capsule"].endswith("aa/library_capsule.jpg")
    assert art["hero"].endswith("bb/library_hero.jpg")
    assert art["logo"].endswith("logo.png")
    assert cards.steam_art("", [str(root)]) == {}


def test_old_flat_cache_layout(tmp_path):
    cache = tmp_path / "Steam" / "appcache" / "librarycache"
    cache.mkdir(parents=True)
    (cache / "570_library_600x900.jpg").write_bytes(b"c")
    (cache / "570_library_hero.jpg").write_bytes(b"h")
    art = cards.steam_art("570", [str(tmp_path / "Steam")])
    assert art["capsule"].endswith("570_library_600x900.jpg") and art["hero"].endswith("570_library_hero.jpg")


def test_local_icon_by_engine_layout(tmp_path):
    game = tmp_path / "Свежая"
    (game / "www" / "icon").mkdir(parents=True)
    (game / "www" / "icon" / "icon.png").write_bytes(b"i")
    assert cards.local_icon(str(game)).endswith("www/icon/icon.png")
    unity = tmp_path / "U"
    (unity / "Game_Data" / "Resources").mkdir(parents=True)
    (unity / "Game_Data" / "Resources" / "UnityPlayer.png").write_bytes(b"i")
    assert cards.local_icon(str(unity)).endswith("UnityPlayer.png")
    assert cards.local_icon(str(tmp_path / "нет")) == ""


def test_card_sums_sessions_and_notes(tmp_path):
    root = steam_cache(tmp_path, "10")
    game = {"name": "Игра", "label": "Unity 2022", "run": "steam", "root": "/g/a", "source": "steam",
            "steam_appid": "10", "protected": False}
    sessions = [{"root": "/g/a", "state": "ended", "duration_seconds": 1800},
                {"root": "/g/a", "state": "ended", "duration_seconds": 600},
                {"root": "/g/b", "state": "ended", "duration_seconds": 9000}]
    notes = [{"root": "/g/a", "text": "босс на мосту", "created": 2.0},
             {"root": "/g/a", "text": "старое", "created": 1.0}]
    mods = [{"enabled": True}, {"enabled": False}]
    got = cards.card(game, {"runs": 3, "last_played": 5.0}, sessions, notes, mods, [str(root)])
    assert got["key"] == "/g/a" and got["engine"] == "Unity 2022" and got["appid"] == "10"
    assert got["minutes"] == 40 and got["launches"] == 3 and got["last_played"] == 5.0
    assert got["notes"] == 2 and got["last_note"] == "босс на мосту"
    assert (got["mods"], got["mods_on"]) == (2, 1)
    assert got["capsule"].endswith("library_capsule.jpg")


def test_detail_says_how_it_runs_and_lists_mods_and_journal():

    class Recipe:
        decisions = [("Оборачиваю в gamescope", "игра 816×624, экран 2560×1440")]
        warnings = ["Нет Proton: поставь GE-Proton"]
    mods = [{"id": "a1", "name": "Перевод", "enabled": True, "priority": 0, "files": ["x"] * 3},
            {"id": "b2", "name": "Читы", "enabled": False, "priority": 1, "files": ["y"]}]
    conflicts = [{"path": "x", "mods": ["a1", "b2"], "winner": "a1", "external": False}]
    history = [{"started": 100.0, "duration_seconds": 3600, "state": "ended", "root": "/g/a"}]
    notes = [{"created": 200.0, "text": "застрял у моста", "id": 7}]
    got = cards.detail_of({"root": "/g/a", "name": "Игра"}, Recipe, mods, conflicts, history, notes)
    assert got["key"] == "/g/a"
    assert got["launch"] == [{"what": "Оборачиваю в gamescope", "why": "игра 816×624, экран 2560×1440"}]
    assert got["warnings"] == ["Нет Proton: поставь GE-Proton"]
    assert [(m["id"], m["enabled"], m["files"], m["conflicts"]) for m in got["mods"]] == \
        [("a1", True, 3, 1), ("b2", False, 1, 1)]
    assert got["mods"][0]["clash_with"] == ["Читы"] and got["mods"][1]["clash_with"] == ["Перевод"]
    assert got["mods"][1]["paths"] == ["y"] and got["mods"][0]["issue"] == ""
    assert got["sessions"] == [{"started": 100.0, "minutes": 60, "state": "ended"}]
    assert got["notes"] == [{"created": 200.0, "text": "застрял у моста"}]
