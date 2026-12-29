"""Register panel HTTP routes separately from LocalWebPlugin dispatch."""

from .desktop_games import DesktopGames


def get_routes(plugin, query: dict) -> dict:
    games = DesktopGames(plugin)
    return {
        "/api/health": plugin.health_table,
        "/api/plugins": plugin.plugin_catalog,
        "/api/gamesmith": lambda: plugin.gamesmith_panel(
            (query.get("view") or ["library"])[0], (query.get("q") or [""])[0]),
        "/api/selfdev": plugin.selfdev_panel,
        "/api/memory/search": lambda: plugin.memory_search(
            (query.get("q") or [""])[0], (query.get("scope") or [""])[0]),
        "/api/status": plugin.status,
        **{
            f"/api/{view}/snapshot": lambda: plugin.home_snapshot(
                (query.get("after") or ["0"])[0]
            )
            for view in ("dashboard", "home")
        },
        "/api/memory": plugin.memory,
        "/api/garden": plugin.garden,
        "/api/ide/tree": lambda: plugin.ide_tree((query.get("path") or [""])[0]),
        "/api/ide/job": lambda: plugin.ide_job((query.get("id") or [""])[0]),
        "/api/ide/file": lambda: plugin.ide_file((query.get("path") or [""])[0]),
        "/api/ide/git": lambda: plugin.ide_git((query.get("root") or [""])[0]),
        "/api/ide/diff": lambda: plugin.ide_diff((query.get("path") or [""])[0]),
        "/api/project": plugin.pulse_panel,
        "/api/lab": plugin.lab_panel,
        "/api/music": lambda: plugin.music_panel(
            projects=(query.get("view") or [""])[0] == "projects"),
        "/api/music/piece": lambda: plugin.music_piece((query.get("id") or [""])[0]),
        "/api/design": plugin.design_panel,
        "/api/studios/assets": lambda: plugin.studio_assets(
            (query.get("source") or [""])[0], int((query.get("limit") or ["24"])[0]),
            int((query.get("offset") or ["0"])[0])),
        "/api/will": plugin.will_panel,
        "/api/habits": plugin.habits_panel,
        "/api/traits": plugin.traits_panel,
        "/api/skills": plugin.skills,
        "/api/journal": lambda: plugin.journal((query.get("session") or [""])[0]),
        "/api/journal/search": lambda: plugin.journal_search((query.get("q") or [""])[0]),
        "/api/settings": plugin.settings,
        "/api/flags": plugin.flags_list,
        "/api/feed": lambda: plugin.live_feed((query.get("after") or ["0"])[0]),
        "/api/work": plugin.work_list,
        "/api/goals": plugin.goals,
        "/api/gallery": plugin.gallery,
        "/api/today": plugin.today,
        "/api/pulse": plugin.pulse,
        "/api/traces": lambda: plugin.traces((query.get("turn") or [""])[0]),
        "/api/games": games.parties,
        "/api/game/parties": games.parties,
        "/api/game/state": lambda: games.state(
            (query.get("party") or [""])[0], (query.get("hero") or [""])[0],
            diagnostics=(query.get("diagnostics") or [""])[0] == "1"),
        "/api/game/history": lambda: games.journal(
            (query.get("party") or [""])[0], (query.get("before") or [""])[0],
            (query.get("revision") or [""])[0],
        ) if "before" in query else games.history(
            (query.get("party") or [""])[0], int((query.get("after") or ["0"])[0] or 0)),
        "/api/chat_history": plugin.chat_history,
        "/api/chat/snapshot": lambda: plugin.conversation_snapshot(query),
        "/api/chat/mark": lambda: plugin.conversation_state(),
        "/api/tasks": plugin.tasks,
        "/api/doctor": plugin.doctor,
        "/api/queue": plugin.queue_panel,
        "/api/avatar/layers": plugin.avatar_layers,
        "/api/avatar/state": plugin.avatar_poll,
        "/api/avatar/settings": plugin.avatar_settings,
        "/api/voice/job": lambda: plugin.voice_job((query.get("id") or [""])[0]),
        "/api/stickers": lambda: plugin.sticker_catalog(query),
    }

def mesh_request(plugin, data):
    try:
        studio = plugin.plugin_of("mesh3d")
    except RuntimeError as exc:
        if isinstance(data, dict) and data.get("action") == "state":
            return {"installed": False, "busy": False}
        raise ValueError("Install mesh3d to start a job") from exc
    return studio.handle(data)


def post_routes(plugin) -> dict:
    games = DesktopGames(plugin)
    return {
        "/api/control": plugin.control,
        "/api/mesh3d": lambda data: mesh_request(plugin, data),
        "/api/video": lambda data: plugin.plugin_of("video").handle(plugin, data),
        "/api/ide/run": plugin.ide_run,
        "/api/ide/cancel": plugin.ide_cancel,
        "/api/ide/symbols": plugin.ide_symbols,
        "/api/ide/context": plugin.ide_context,
        "/api/ide/intelligence": plugin.ide_intelligence,
        "/api/ide/syntax": plugin.ide_syntax,
        "/api/ide/save": plugin.ide_save,
        "/api/ide/check": plugin.ide_check,
        "/api/ide/test": plugin.ide_test,
        "/api/ide/commit": plugin.ide_commit,
        "/api/lab": plugin.lab_action,
        "/api/music": plugin.music_action,
        "/api/design/doc": plugin.design_doc,
        "/api/studios/transfer": plugin.studio_transfer,
        "/api/imagine": plugin.imagine_api,
        "/api/gamesmith/hint": plugin.gamesmith_hint,
        "/api/selfdev": plugin.selfdev_action,
        "/api/memory": plugin.memory_action,
        "/api/habits": plugin.habits_action,
        "/api/traits": plugin.traits_action,
        "/api/skills": plugin.skill_action,
        "/api/work": plugin.work_action,
        "/api/goal": lambda d: plugin.goal_action(
            str(d.get("action") or ""), int(d.get("id") or 0)),
        "/api/settings": plugin.settings_save,
        "/api/flags/set": plugin.flags_set,
        "/api/gm/start": games.start,
        "/api/game/say": lambda data: games.perform(plugin.game_say, data),
        "/api/game/act": lambda data: games.perform(plugin.game_act, data),
        "/api/notify": plugin.notify_owner,
        "/api/tasks": plugin.tasks_action,
        "/api/avatar/transport": plugin.avatar_transport,
        "/api/avatar/settings": plugin.avatar_settings_save,
        "/api/voice/listen": plugin.voice_listen,
        "/api/voice/say": plugin.voice_say,
        "/api/voice/stop": plugin.voice_stop,
        "/api/voice/studio": plugin.voice_studio,
        "/api/stickers/send": plugin.sticker_send,
    }
