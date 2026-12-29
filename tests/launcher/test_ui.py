"""Open and navigate the launcher offscreen."""
import os
import time
from pathlib import Path

import fakegames as F
import pytest

pytest.importorskip("PySide6.QtWidgets")




@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def win(request, app, tmp_path, sysinfo, monkeypatch):
    from gamesmith import detect as D
    from gamesmith import library as L
    from gamesmith import tuning as T
    from gamesmith import ui
    monkeypatch.setattr(T, 'probe', lambda force=False: dict(sysinfo))
    if getattr(request, "param", "populated") == "populated":
        games = tmp_path / 'Games'
        F.library(str(games))
        lib = L.load()
        lib['roots'] = [str(games)]
        for g in D.scan([str(games)]):
            lib['games'][g['root']] = {'detect': g}
        L.save(lib)
    w = ui.Launcher()
    w.show()
    yield w
    w.poller.stop()
    w.close()


def _pump(app, sec=0.3):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def test_every_game_card_renders(app, win):
    assert win.list.count() == 7
    for i in range(win.list.count()):
        win.list.setCurrentRow(i)
        _pump(app, 0.05)
        assert win.right_stack.currentIndex() == 0
        assert win.dec_box.count() > 0
        assert win.btn_play.isEnabled()


def test_game_hub_changes_with_engine_and_opens_analysis(win, monkeypatch):
    engines = {g['engine']: g for g in win.games}
    for engine in ('unity', 'unreal', 'rpgmaker-mv'):
        game = engines[engine]
        win._fill_game(game)
        assert win.stage_title.text()
        assert win.stage_text.text()
        assert win.stage_art._mark
        assert win.stage_art._color.isValid()
    opened = []
    monkeypatch.setattr(win, '_open_mod_dialog', lambda tab: opened.append(tab))
    win.stage_primary.click()
    assert opened == [-1]


def test_play_button_stays_compact_when_game_card_narrows(app, win):
    from PySide6.QtWidgets import QBoxLayout

    for width, stacked in ((1240, False), (920, True)):
        win.resize(width, 800 if width == 1240 else 600)
        _pump(app, 0.08)
        assert (win.hero_layout.direction() == QBoxLayout.TopToBottom) == stacked
        assert 180 <= win.btn_play.width() <= 260
        assert win.btn_play.parentWidget().height() <= (160 if width == 1240 else 220)


def test_filters_and_search(app, win):
    win._set_filter('native')
    assert all('без Wine' in win.list.item(i).data(0x0101)['sub'] for i in range(win.list.count()))
    win._set_filter('all')
    win.search.setText('neon')
    assert win.list.count() == 1
    win.search.setText('zzz')
    assert win.list_stack.currentIndex() == 1


def test_unity_card_shows_loader_state_and_hotkeys(win):
    game = next(g for g in win.games if g['engine'] == 'unity')
    for i in range(win.list.count()):
        if win.list.item(i).data(0x0100) == game['root']:
            win.list.setCurrentRow(i)
            break
    win._fill_cheats(game, {})
    assert win.btn_prepare.isVisible()
    assert 'F7' in win.lbl_index.text()
    assert win.ck_cheats.isVisible()


def test_steam_game_has_direct_mods_button(win):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QListWidgetItem

    page = win.steam_page
    item = QListWidgetItem('Skyrim')
    item.setData(Qt.UserRole, {'appid': '489830', 'name': 'Skyrim', 'installed': True})
    page._detail(item)
    assert not page.mods.isHidden()
    opened = []
    page.open_mods.disconnect(win.open_steam_mods)
    page.open_mods.connect(opened.append)
    page.mods.click()
    assert opened == ['489830']


def test_linked_mo2_collection_does_not_replace_game_play(win, monkeypatch):
    from gamesmith import mo2
    game = win.current()
    game['steam_appid'] = '489830'
    game['run'] = 'steam'
    monkeypatch.setattr(mo2, 'linked_instance', lambda _game: {'path': '/tmp/pack'})
    monkeypatch.setattr(mo2, 'has_link', lambda _game: True)
    win._update_play()
    assert 'Играть' in win.btn_play.text()


def test_unknown_game_has_no_loader(win, tmp_path):
    from gamesmith import detect as D
    root = tmp_path / 'new game'
    root.mkdir()
    (root / 'Game.exe').write_bytes(b'MZ')
    game = D.detect(str(root))
    win.lib['games'][str(root)] = {'detect': game}
    win._reload_from_cache()
    win._fill_cheats(game, {})
    assert win.cheat_row.isVisible()
    assert not win.ck_cheats.isEnabled()


def test_ready_unreal_loader_uses_existing_files_without_download(win, tmp_path, monkeypatch):
    from gamesmith import detect as D
    from gamesmith import modloaders as ML
    from gamesmith import tuning as T
    root = F.unreal(str(tmp_path / 'Unreal'))
    game = D.detect(root)
    bindir = tmp_path / 'Unreal' / 'Proj' / 'Binaries' / 'Win64'
    (bindir / 'dwmapi.dll').write_bytes(b'x')
    (bindir / 'ue4ss').mkdir()
    (bindir / 'ue4ss' / 'UE4SS.dll').write_bytes(b'x')
    (tmp_path / 'Unreal' / ML.MANIFEST).write_text('{"loaders":["ue4ss"]}')
    win.lib['games'][root] = {'detect': game, 'cfg': {'cheats': True}}
    monkeypatch.setattr(ML, 'install_ue4ss', lambda *_args, **_kw: (_ for _ in ()).throw(
        AssertionError('ready loader was downloaded again')))
    recipe = T.make_recipe(game, win.sys)
    from gamesmith import play
    play._loaders(game, {'cheats': True}, recipe, False, lambda _t: None)
    assert recipe.env['WINEDLLOVERRIDES'] == 'dwmapi=n,b'


def test_our_loader_without_setting_still_gets_dll_override(win, tmp_path, monkeypatch):

    from gamesmith import detect as D
    from gamesmith import modloaders as ML
    from gamesmith import tuning as T
    root = F.unreal(str(tmp_path / 'Unreal'))
    game = D.detect(root)
    bindir = tmp_path / 'Unreal' / 'Proj' / 'Binaries' / 'Win64'
    (bindir / 'dwmapi.dll').write_bytes(b'x')
    (bindir / 'ue4ss').mkdir()
    (bindir / 'ue4ss' / 'UE4SS.dll').write_bytes(b'x')
    (tmp_path / 'Unreal' / ML.MANIFEST).write_text('{"loaders":["ue4ss"]}')
    boom = lambda *_a, **_k: (_ for _ in ()).throw(AssertionError('без настройки загрузчик не трогаем'))  # noqa: E731
    monkeypatch.setattr(ML, 'install_ue4ss', boom)
    monkeypatch.setattr(ML, 'uninstall', boom)
    recipe = T.make_recipe(game, win.sys)
    from gamesmith import play
    play._loaders(game, {}, recipe, False, lambda _t: None)
    assert recipe.env['WINEDLLOVERRIDES'] == 'dwmapi=n,b'
    other = T.make_recipe(D.detect(F.unreal(str(tmp_path / 'Clean'))), win.sys)
    play._loaders(D.detect(str(tmp_path / 'Clean')), {}, other, False, lambda _t: None)
    assert 'WINEDLLOVERRIDES' not in other.env


def test_override_persists(app, win):
    from gamesmith import library as L
    for i in range(win.list.count()):
        if 'Unity' in win.list.item(i).data(0x0101)['sub']:
            win.list.setCurrentRow(i)
    win.ov['gamescope'].setCurrentIndex(2)
    g = win.current()
    assert L.load()['games'][g['root']]['ov']['gamescope'] is False
    assert not win.recipe.wrap


def test_play_rpgm_with_local_nwjs(app, win):
    from gamesmith import paths
    d = Path(paths.runtimes_dir()) / 'nwjs-sdk-v0.92.0-linux-x64'
    d.mkdir(parents=True)
    nw = d / 'nw'
    with nw.open('w', encoding='utf-8') as f:
        f.write('#!/bin/sh\nsleep 20\n')
    nw.chmod(0o755)
    for i in range(win.list.count()):
        if 'MV' in win.list.item(i).data(0x0101)['sub']:
            win.list.setCurrentRow(i)
    g = win.current()
    assert not win.ck_cheats.isChecked()
    win.play()
    _pump(app)
    assert not (Path(g['root']) / 'www' / 'gamesmith.menu.js').exists()
    assert (win.lib['games'][g['root']].get('runs') or 0) == 1
    os.system(f"pkill -f '{nw}'")


def test_system_dialog_and_welcome(app, win):
    from gamesmith import uikit as K
    d = K.SystemDialog(win.sys, win)
    d.show()
    _pump(app, 0.05)
    d.close()
    win._show_welcome()
    assert win.right_stack.currentIndex() == 1


def test_run_task_propagates_result_and_errors(app, win):
    from gamesmith import uikit as K
    assert K.run_task(win, 't', lambda rep: (rep('шаг', 0.5), 42)[1]) == 42
    with pytest.raises(ValueError):
        K.run_task(win, 't', lambda rep: (_ for _ in ()).throw(ValueError('x')))


def test_launcher_draws_controls_in_the_client_area(app, win):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QPushButton

    assert win.windowFlags() & Qt.FramelessWindowHint
    button = win.findChild(QPushButton, 'windowMaximize')
    assert button and button.isVisible()
    button.click()
    _pump(app, .05)
    assert win.isMaximized() and button.accessibleName() == 'Восстановить окно'
    button.click()
    _pump(app, .05)
    assert not win.isMaximized()


def test_gameplay_additions_remain_disabled_for_marked_online_games(win, monkeypatch):
    from gamesmith import library as lib
    from gamesmith import runners as runners

    game = next(g for g in win.games if g['engine'] == 'rpgmaker-mv')
    lib.set_cfg(win.lib, game['root'], 'cheats', True)
    from gamesmith import nwjs, play
    monkeypatch.setattr(nwjs, 'pick', lambda *_a: '/nw')
    game = dict(game, online=True)
    win._fill_cheats(game, {'cheats': True})
    assert not win.ck_cheats.isEnabled()
    assert play.gameplay_locked(game)
    monkeypatch.setattr(play, 'sync_scripts', lambda *_: pytest.fail('Изменена сетевая игра'))
    monkeypatch.setattr(runners, 'launch', lambda *_a, **_k: (True, []))
    win._launch(game)


def test_installed_steam_launch_uses_steam_workspace_and_restores_local_selection(app, win, monkeypatch):
    from gamesmith import steam, steam_companion

    local = win.current()
    entry = {'appid': '42', 'name': 'Steam Game', 'root': win.games[-1]['root'], 'size_gb': 1}
    assert entry['root'] != local['root']
    monkeypatch.setattr(steam, 'installed', lambda: [entry])
    monkeypatch.setattr(steam_companion, 'refresh', lambda *_: {})
    launched = []
    monkeypatch.setattr(win, 'play', lambda: launched.append(win.current()['steam_appid']))
    win.open_steam_game('42', play=True)
    assert launched == ['42']
    assert win.sections.currentIndex() == 1 and win.current()['steam_appid'] == '42'
    assert all(win.list.item(i).data(0x0100) != entry['root'] for i in range(win.list.count()))
    assert win.steam_page.view == 'installed' and win.steam_page.list.count() == 1
    assert win.right_stack.isVisible()
    win._show_workspace(0)
    _pump(app, .08)
    assert win.current()['root'] == local['root']
    assert win.right_stack.isVisible() and win.title.text() == local['name']


def test_giveaway_opens_the_store_only_after_confirmation(app, win, monkeypatch):
    from gamesmith import steam_companion, steam_page

    page = win.steam_page
    row = {'name': 'Puzzle', 'appid': '42', 'offer_ref': 'free:42',
           'confirmed': True, 'url': 'https://store.steampowered.com/app/42/'}
    monkeypatch.setattr(steam_companion, 'snapshot', lambda view, *_: {
        'connected': False, 'rows': [row] if view == 'free' else [],
    })
    monkeypatch.setattr(steam_companion, 'refresh', lambda *_: {})
    monkeypatch.setattr(steam_page.source, 'cover', lambda *_: None)
    checked = []
    monkeypatch.setattr(steam_companion, 'verify_offer', lambda ref: checked.append(ref) or {
        'status': 'confirmed', 'url': row['url'], 'message': '0 ₽',
    })
    opened = []
    monkeypatch.setattr(steam_page.QDesktopServices, 'openUrl', lambda url: opened.append(url.toString()) or True)
    win.sections.setCurrentIndex(1)
    page.tabs.setCurrentIndex(next(i for i, item in enumerate(steam_page.VIEWS) if item[0] == 'free'))
    assert page.main_action.isVisible() and not page.chat.isVisible()
    assert not page.claim.isVisible()
    page.main_action.click()
    deadline = time.monotonic() + 5
    while not page.claim.isVisible() and time.monotonic() < deadline:
        _pump(app, 0.02)
    assert checked == ['free:42'] and page.claim.isVisible() and not opened
    page.claim.click()
    assert opened == [row['url']]


def test_counts_agree_with_number():
    from gamesmith.uikit import count
    assert count(1, 'решение', 'решения', 'решений') == '1 решение'
    assert count(2, 'решение', 'решения', 'решений') == '2 решения'
    assert count(5, 'решение', 'решения', 'решений') == '5 решений'
    assert count(12, 'решение', 'решения', 'решений') == '12 решений'
    assert count(21, 'решение', 'решения', 'решений') == '21 решение'


def test_launcher_enter_acts_only_on_the_focused_control(app, win, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    launches = []
    monkeypatch.setattr(win, 'play', lambda: launches.append(win.current()['root']))
    _pump(app, 0.08)
    flt = win.filter_btns['native']
    flt.setFocus()
    QTest.keyClick(flt, Qt.Key_Return)
    assert not launches
    assert flt.isChecked()
    win._set_filter('all')
    win.search.setFocus()
    win.search.setText('neon')
    QTest.keyClick(win.search, Qt.Key_Return)
    assert win.list.hasFocus() and not launches
    QTest.keyClick(win.list, Qt.Key_Return)
    assert launches == [win.current()['root']]


def test_empty_filter_can_be_reset_with_keyboard(app, win):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    _pump(app, 0.08)
    win._set_filter('running')
    win.search.setText('zzz')
    assert win.list.count() == 0
    assert win.reset_search.isVisible()
    win.reset_search.setFocus()
    QTest.keyClick(win.reset_search, Qt.Key_Space)
    assert win.search.hasFocus() and not win.search.text()
    assert win.list.count() == 7 and win.flt == 'all'
    assert not win.reset_search.isVisible()


def test_custom_game_rows_have_accessible_text(win):
    from PySide6.QtCore import Qt

    assert win.search.accessibleName() and win.list.accessibleName()
    assert win.btn_rescan.accessibleName()
    for row in range(win.list.count()):
        item = win.list.item(row)
        card = item.data(0x0101)
        assert card['name'] in item.data(Qt.AccessibleTextRole)
        assert card['sub'] in item.data(Qt.AccessibleTextRole)


def test_filtered_games_do_not_show_first_launch_screen(app, win):
    win.resize(920, 600)
    win.search.setText('unlikely-no-such-game')
    _pump(app, 0.05)
    assert win.right_stack.currentIndex() == 2
    assert win.edit_search.isVisible()
    win.edit_search.click()
    assert win.search.selectedText() == win.search.text()
    win._show_workspace(1)
    win._show_workspace(0)
    assert win.right_stack.currentIndex() == 2


@pytest.mark.parametrize("win", ["empty"], indirect=True)
def test_first_launch_buttons_fit_small_window(app, win):
    from PySide6.QtWidgets import QPushButton

    win.resize(920, 600)
    _pump(app, 0.2)
    assert not win.games and not win.list.count()
    assert win.right_stack.currentIndex() == 1
    page = win.right_stack.currentWidget()
    assert len(page.findChildren(QPushButton)) >= 3
    for button in page.findChildren(QPushButton):
        assert button.width() >= button.fontMetrics().horizontalAdvance(button.text()) + 16, button.text()
