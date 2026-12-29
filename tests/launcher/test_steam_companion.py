from pathlib import Path

from gamesmith import steam
from gamesmith import steam_companion as companion


def test_client_library_includes_unplayed_family_game(tmp_path, monkeypatch):
    from gamesmith import steam_account as account

    root = tmp_path / 'Steam'
    (root / 'appcache/librarycache/489830').mkdir(parents=True)
    (root / 'appcache/librarycache/228980').mkdir()
    monkeypatch.setattr(steam, 'installed', lambda: [])
    monkeypatch.setattr(account, 'activity', lambda *_: {})
    monkeypatch.setattr(account, 'metadata', lambda _root, _ids: {
        '489830': {'name': 'Skyrim Special Edition', 'type': 'game', 'tags': []},
        '228980': {'name': 'Steam Runtime', 'type': 'tool', 'tags': []},
    })
    rows = account.account_games((root, '76561197960265729'))
    assert [(r['appid'], r['name'], r['owned']) for r in rows] == [
        ('489830', 'Skyrim Special Edition', False)]


def test_steam_url_never_accepts_extra_arguments(monkeypatch):
    monkeypatch.setattr(steam.shutil, 'which', lambda name: '/bin/steam' if name == 'steam' else None)
    assert steam.action_argv('install', '4732690') == ['/bin/steam', 'steam://install/4732690']
    assert steam.action_argv('install', '1/../uninstall/2') is None
    assert steam.action_argv('uninstall', '42') is None


def test_promos_need_an_explicit_label_and_are_deduplicated():
    assert companion.promo_codes('Patch ABCDE. Redeem code: ELIZA2026; gift code: ELIZA2026.') == ['ELIZA2026']
    assert companion.promo_codes('Patch notes, code examples. Redeem code: [Oroberyl x 100]') == []


def test_only_steam_free_to_keep_offer_can_trigger_claim_alert():
    assert companion.free_to_keep('<h2>Play until November 26</h2><span>-100%</span>') is False
    assert companion.free_to_keep('<div>Free to Play</div>') is False
    assert companion.free_to_keep('<div class="game_area_purchase_game">Free to keep when you get it before Nov 26.'
                                  '<span>-100%</span><div class="discount_final_price" data-price-final="0">'
                                  '$0.00</div></div>') is True


def test_refresh_stays_account_local_and_reports_new_events_once(monkeypatch, tmp_path):
    from unittest.mock import Mock

    from gamesmith import steam_sources as source

    sid = ['76561197960265729']
    monkeypatch.setattr(companion.account, 'account', lambda: (tmp_path, sid[0]))
    monkeypatch.setattr(companion.account, 'account_games', lambda *_: [])
    monkeypatch.setattr(companion.account, 'metadata', lambda *_: {})
    monkeypatch.setattr(source, 'profile', lambda *_: {'current': '42', 'current_name': 'Puzzle'})
    monkeypatch.setattr(source, 'owned', lambda *_: None)
    monkeypatch.setattr(source, 'wishlist', lambda *_: ['42'])
    monkeypatch.setattr(source, 'specials', list)
    monkeypatch.setattr(source, 'names', lambda _: {'42': 'Puzzle'})
    monkeypatch.setattr(source, 'giveaways', list)
    monkeypatch.setattr(source, 'free_candidates', lambda: ['51', '52'])
    monkeypatch.setattr(source, 'verify_free', lambda aid: False if aid == '52' else {
        'appid': aid, 'name': 'A Gift', 'confirmed': True, 'url': source.store_url(aid),
    })
    now = 1_000_000_000
    monkeypatch.setattr(companion.time, 'time', lambda: now)
    monkeypatch.setattr(source, 'prices', lambda *_: {'42': {
        'discount': 50, 'price': 300, 'currency': 'RUB', 'deadline': 0,
    }})
    news = Mock(return_value=[{'id': '1234', 'appid': '42', 'name': 'Puzzle', 'title': 'Update',
                              'published': now, 'codes': ['ELIZA2026'], 'url': source.store_url('42')}])
    monkeypatch.setattr(source, 'news', news)
    first = companion.refresh()
    assert {row['id'].split(':', 1)[0] for row in first['rows']} == {'sale', 'free', 'code'}
    assert first['errors'] == []
    assert companion.refresh(force=True)['rows'] == first['rows']
    assert companion.snapshot('watch')['rows'][0]['live']
    companion.perform('follow', '42')
    assert companion.snapshot('watch')['rows'][0]['following']
    assert companion.refresh()['rows'] == first['rows']
    sid[0] = '76561197960265730'
    assert not companion.snapshot('alerts')['rows']
    assert not companion.snapshot('watch')['rows']


def test_store_install_delegates_confirmation_to_client(monkeypatch, tmp_path):
    from unittest.mock import Mock

    monkeypatch.setattr(companion.account, 'account', lambda: (tmp_path, '76561197960265729'))
    monkeypatch.setattr(steam, 'action_argv', lambda action, aid, **_: ['steam', f'steam://{action}/{aid}'])
    proc = Mock(return_value=0)
    spawn = Mock(return_value=proc)
    proc.wait.return_value = 0
    monkeypatch.setattr(companion.subprocess, 'Popen', spawn)
    assert companion.perform('install', '42') == 'Открываю окно установки Steam.'
    assert spawn.call_args.args[0] == ['steam', 'steam://install/42']


def test_wolf_accepts_packed_and_unpacked_game_and_picks_the_player(tmp_path):
    from gamesmith import detect, runners

    (tmp_path / 'GamePro.exe').touch()
    (tmp_path / 'Config.exe').touch()
    packed = tmp_path / 'Data.wolf'
    packed.touch()
    game = detect.detect(tmp_path)
    assert game['engine'] == 'wolfrpg' and game['wolf_layout'] == 'packed'
    assert runners.pick_exe(game, {}) == 'GamePro.exe'
    packed.unlink()
    data = tmp_path / 'Data' / 'BasicData'
    data.mkdir(parents=True)
    (data / 'Game.dat').touch()
    assert detect.detect(tmp_path)['wolf_layout'] == 'unpacked'


def test_watch_change_survives_a_sync_already_in_flight(monkeypatch, tmp_path):
    from threading import Event, Thread

    sid = '76561197960265729'
    monkeypatch.setattr(companion.account, 'account', lambda: (tmp_path, sid))
    monkeypatch.setattr(companion.account, 'local_current', lambda _: None)
    syncing, finish = Event(), Event()

    def update(_, state, now, _playing):
        syncing.set()
        assert finish.wait(5)
        state['updated'] = now

    monkeypatch.setattr(companion, '_update', update)
    worker = Thread(target=companion.refresh, daemon=True)
    worker.start()
    try:
        assert syncing.wait(5)
        companion.perform('follow', '42')
    finally:
        finish.set()
        worker.join(5)
    assert not worker.is_alive()
    state = companion._load(sid)
    assert state['watch'] == ['42'] and state['sync_needed']


def test_offer_recheck_looks_up_exact_store_game_for_key_giveaway(monkeypatch, tmp_path):
    from gamesmith import steam_sources as source

    sid = '76561197960265729'
    monkeypatch.setattr(companion.account, 'account', lambda: (tmp_path, sid))
    with companion._lock(sid):
        companion._save(sid, {'alerts': [{'id': 'keys:81', 'name': 'Dwarven Realms (Steam) Key Giveaway'}]})
    monkeypatch.setattr(source, 'exact_app', lambda name: '2015240' if name == 'Dwarven Realms' else '')
    monkeypatch.setattr(source, 'verify_free', lambda aid: False if aid == '2015240' else None)
    result = companion.verify_offer('keys:81')
    assert result['status'] == 'external_keys' and not result.get('url')


def test_free_offer_needs_zero_price_in_the_same_purchase_box():
    from gamesmith import steam_sources as source

    text = "Free to keep when you get it before Nov 25 @ 10:00am."
    zero = '<div class="discount_pct">-100%</div><div class="discount_final_price" data-price-final="0">$0.00</div>'
    html = '<div class="game_area_purchase_game"><h1>Get Puzzle</h1><p>' + text + '</p>' + zero + '</div>'
    assert source.free_to_keep(html)
    assert not source.free_to_keep(html.replace('data-price-final="0"', 'data-price-final="999"'))
    assert not source.free_to_keep(html.replace('game_area_purchase_game', 'steam_news'))
    assert not source.free_to_keep(html.replace(text, 'Play for free until Nov 25'))
    assert not source.free_to_keep(html.replace('<h1>Get Puzzle</h1>', '<h1>Get Puzzle DLC</h1>'), title='Puzzle')


def test_plain_drops_steam_bbcode_media_and_tags():
    """Remove embedded Steam image markup from displayed news."""
    from gamesmith.steam_sources import plain
    raw = ('[img src="{STEAM_CLAN_IMAGE}/42501705/a5.png"][/img] Save up to 75% '
           '[previewyoutube=abc123;full][/previewyoutube][quote]Цитата[/quote] '
           '[spoiler]тайна[/spoiler][hr][/hr][url=https://x.y]ссылка[/url] [EN] версия')
    text = plain(raw)
    assert text == 'Save up to 75% Цитата тайна ссылка [EN] версия', text


def test_store_region_comes_from_settings_and_drops_foreign_prices(monkeypatch, tmp_path):

    from gamesmith import library as L
    from gamesmith import steam_sources as source

    assert 'cc=' not in source._store('/api/appdetails', appids='1')
    lib = L.load()
    lib['settings']['steam_country'] = 'kz'
    L.save(lib)
    assert source.region() == 'kz'
    assert 'cc=kz' in source._store('/api/appdetails', appids='1')
    monkeypatch.setenv('GAMESMITH_STEAM_COUNTRY', 'TR')
    assert source.region() == 'tr', 'переменная окружения главнее настройки'
    monkeypatch.delenv('GAMESMITH_STEAM_COUNTRY')

    sid = '76561197960265729'
    monkeypatch.setattr(companion.account, 'account', lambda: (tmp_path, sid))
    monkeypatch.setattr(companion.account, 'account_games', lambda *_: [])
    monkeypatch.setattr(companion.account, 'metadata', lambda *_: {})
    for name, value in (('profile', lambda *_: {}), ('owned', lambda *_: None),
                        ('wishlist', lambda *_: ['42']), ('specials', list),
                        ('names', lambda _: {'42': 'Puzzle'}), ('giveaways', list),
                        ('free_candidates', list), ('verify_free', lambda _: False),
                        ('news', lambda *_: [])):
        monkeypatch.setattr(source, name, value)
    monkeypatch.setattr(source, 'prices', lambda *_: None)
    state = {'deals': [{'appid': '42', 'discount': 50, 'price': 300, 'currency': 'EUR',
                        'checked': int(companion.time.time()), 'deadline': 0}]}
    Path(companion._file(sid)).parent.mkdir(parents=True, exist_ok=True)
    companion._save(sid, state)
    companion.refresh()
    assert not companion.snapshot('deals')['rows'], 'евро от прошлого региона не остаются'
