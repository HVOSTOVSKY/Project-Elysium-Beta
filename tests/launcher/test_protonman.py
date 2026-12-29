"""test protonman."""
import hashlib
import io
import tarfile
from pathlib import Path

import pytest

GE = [{'tag_name': 'GE-Proton11-17', 'published_at': '2026-12-06T08:13:18Z', 'prerelease': False, 'draft': False,
       'assets': [{'name': 'GE-Proton11-17-aarch64.tar.gz', 'size': 1, 'browser_download_url': 'https://x/a'},
                  {'name': 'GE-Proton11-17-x86_64.tar.gz', 'size': 598770705,
                   'browser_download_url': 'https://x/GE-Proton11-17-x86_64.tar.gz'},
                  {'name': 'GE-Proton11-17-x86_64.sha512sum', 'size': 159,
                   'browser_download_url': 'https://x/GE-Proton11-17-x86_64.sha512sum'}]},
      {'tag_name': 'GE-Proton10-34', 'published_at': '2026-05-01T00:00:00Z', 'prerelease': False, 'draft': False,
       'assets': [{'name': 'GE-Proton10-34.tar.gz', 'size': 500, 'browser_download_url': 'https://x/GE-Proton10-34.tar.gz'},
                  {'name': 'GE-Proton10-34.sha512sum', 'size': 1, 'browser_download_url': 'https://x/s'}]}]
CACHY = [{'tag_name': 'cachyos-11.0-20261203-nightly', 'published_at': '2026-12-08T08:25:29Z', 'prerelease': True,
          'draft': False, 'assets': []},
         {'tag_name': 'cachyos-11.0-20261015-slr', 'published_at': '2026-10-20T21:21:40Z', 'prerelease': False,
          'draft': False,
          'assets': [{'name': 'proton-cachyos-11.0-20261015-slr-x86_64_v3.tar.xz', 'size': 2, 'browser_download_url': 'https://x/v3'},
                     {'name': 'proton-cachyos-11.0-20261015-slr-x86_64.tar.xz', 'size': 347335620,
                      'browser_download_url': 'https://x/c.tar.xz'},
                     {'name': 'proton-cachyos-11.0-20261015-slr-x86_64.sha512sum', 'size': 3,
                      'browser_download_url': 'https://x/c.sha512sum'}]}]


def _fetch(url, timeout=20):
    if 'proton-ge-custom' in url:
        return GE
    if 'proton-cachyos' in url:
        return CACHY
    raise AssertionError(url)


def _build(base, name):
    d = base / name
    d.mkdir(parents=True)
    (d / 'proton').write_text('#!/bin/sh')
    (d / 'files.bin').write_bytes(b'x' * 1000)
    return d


@pytest.fixture
def steam(tmp_path, monkeypatch):
    """Provide Steam compatibility tools, settings and a system installation."""
    from gamesmith import steam as ST
    root = tmp_path / 'Steam'
    (root / 'config').mkdir(parents=True)
    (root / 'steamapps').mkdir()
    monkeypatch.setattr(ST, 'STEAM_ROOTS', (str(root),))
    system = tmp_path / 'usr-compat'
    system.mkdir()
    monkeypatch.setattr(ST, 'SYSTEM_COMPAT_DIRS', (str(system),))
    compat = root / 'compatibilitytools.d'
    compat.mkdir()
    return root, compat, system


def _mapping(root, mapping):
    body = ''.join(f'"{a}" {{ "name" "{n}" "priority" "250" }}' for a, n in mapping.items())
    (root / 'config' / 'config.vdf').write_text(
        '"InstallConfigStore" { "Software" { "Valve" { "Steam" { "CompatToolMapping" { ' + body + ' } } } } }')


def test_releases_keep_stable_x86_64_assets_only(steam, monkeypatch):
    from gamesmith import protonman as PM
    rel = PM.releases(fetch=_fetch)
    ge = rel['families']['ge']
    assert [r['tag'] for r in ge] == ['GE-Proton11-17', 'GE-Proton10-34']
    assert ge[0]['url'].endswith('GE-Proton11-17-x86_64.tar.gz') and ge[0]['sha_url'].endswith('x86_64.sha512sum')
    cachy = rel['families']['cachyos']
    assert [r['tag'] for r in cachy] == ['cachyos-11.0-20261015-slr']
    assert cachy[0]['url'] == 'https://x/c.tar.xz'


def test_releases_fall_back_to_cache_when_offline(steam):
    from gamesmith import net
    from gamesmith import protonman as PM
    PM.releases(fetch=_fetch)

    def down(url, timeout=20):
        raise net.DownloadError('нет сети')
    got = PM.releases(force=True, fetch=down)
    assert got['offline'] is True and got['families']['ge'][0]['tag'] == 'GE-Proton11-17'


def test_status_offers_update_and_names_holders(steam, monkeypatch):
    from gamesmith import protonman as PM
    root, compat, system = steam
    _build(compat, 'GE-Proton11-9-x86_64')
    _build(compat, 'GE-Proton10-34')
    _build(system, 'proton-cachyos-slr')
    _mapping(root, {'0': 'proton-cachyos-slr', '2237970': 'GE-Proton10-34'})
    monkeypatch.setattr(PM, 'fetch_json', _fetch)
    st = PM.status()
    by = {b['name']: b for b in st['installed']}
    assert by['proton-cachyos-slr']['kind'] == 'system' and not by['proton-cachyos-slr']['removable']
    assert any('по умолчанию' in h for h in by['proton-cachyos-slr']['held_by'])
    assert by['GE-Proton10-34']['held_by'] and not by['GE-Proton10-34']['removable']
    offers = {u['tag']: u for u in st['updates']}
    assert 'GE-Proton11-17' in offers and offers['GE-Proton11-17']['newest_installed'] == 'GE-Proton11-9-x86_64'
    assert offers['GE-Proton11-17']['size'] == 598770705
    assert 'cachyos-11.0-20261015-slr' in offers


def test_installed_latest_is_not_offered_and_old_free_build_is_cleanup(steam, monkeypatch):
    from gamesmith import protonman as PM
    root, compat, _system = steam
    _build(compat, 'GE-Proton11-17')
    _build(compat, 'GE-Proton11-9-x86_64')
    _build(compat, 'proton-cachyos-11.0-20261015-slr-x86_64')
    _mapping(root, {})
    monkeypatch.setattr(PM, 'fetch_json', _fetch)
    st = PM.status()
    assert st['updates'] == []
    assert [c['name'] for c in st['cleanup']] == ['GE-Proton11-9-x86_64']
    assert st['cleanup'][0]['bytes'] >= 1000


def test_game_pinned_to_missing_build_gets_advice(steam, monkeypatch):
    from gamesmith import library as L
    from gamesmith import protonman as PM
    root, compat, _system = steam
    _build(compat, 'GE-Proton11-17')
    _mapping(root, {'2237970': 'GE-Proton10-34'})
    lib = L.load()
    lib['games']['/g/dark'] = {'detect': {'root': '/g/dark', 'name': 'Darkest', 'engine': 'unity',
                                          'run': 'steam', 'steam_appid': '2237970'}}
    L.save(lib)
    monkeypatch.setattr(PM, 'fetch_json', _fetch)
    advice = PM.status()['advice']
    assert advice[0]['game'] == 'Darkest' and advice[0]['tag'] == 'GE-Proton10-34'
    assert 'GE-Proton10-34' in advice[0]['why']


def _archive(tmp_path, top):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as t:
        data = b'#!/bin/sh\n'
        info = tarfile.TarInfo(f'{top}/proton')
        info.size = len(data)
        t.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def test_install_verifies_sha512_and_lands_in_compat_dir(steam, tmp_path, monkeypatch):
    from gamesmith import net
    from gamesmith import protonman as PM
    _root, compat, _system = steam
    blob = _archive(tmp_path, 'GE-Proton11-17')
    digest = hashlib.sha512(blob).hexdigest()
    monkeypatch.setattr(PM, 'fetch_json', _fetch)

    def download(url, dest, progress=None, sha=None, timeout=60):
        with Path(dest).open('wb') as fh:
            fh.write(blob)
        return dest
    monkeypatch.setattr(net, 'download', download)
    monkeypatch.setattr(PM, 'fetch_text', lambda url, timeout=20: f'{digest}  GE-Proton11-17-x86_64.tar.gz\n')
    assert PM.install('ge', 'GE-Proton11-17') == 'GE-Proton11-17'
    assert (compat / 'GE-Proton11-17' / 'proton').is_file()
    with pytest.raises(ValueError, match='уже'):
        PM.install('ge', 'GE-Proton11-17')


def test_install_refuses_bad_checksum(steam, tmp_path, monkeypatch):
    from gamesmith import net
    from gamesmith import protonman as PM
    _root, compat, _system = steam
    blob = _archive(tmp_path, 'GE-Proton11-17')
    monkeypatch.setattr(PM, 'fetch_json', _fetch)
    monkeypatch.setattr(net, 'download', lambda url, dest, **kw: Path(dest).write_bytes(blob) and dest)
    monkeypatch.setattr(PM, 'fetch_text', lambda url, timeout=20: '00' * 64 + '  x.tar.gz')
    with pytest.raises(ValueError, match='сумм'):
        PM.install('ge', 'GE-Proton11-17')
    assert not (compat / 'GE-Proton11-17').exists()


def test_remove_trashes_only_free_user_builds(steam, monkeypatch):
    from gamesmith import protonman as PM
    root, compat, system = steam
    _build(compat, 'GE-Proton10-34')
    _build(compat, 'GE-Proton11-9-x86_64')
    _build(system, 'proton-cachyos-slr')
    _mapping(root, {'2237970': 'GE-Proton10-34'})
    trashed = []
    monkeypatch.setattr(PM, '_trash', lambda path: trashed.append(Path(path).name))
    assert PM.remove(['GE-Proton11-9-x86_64']) == ['GE-Proton11-9-x86_64']
    with pytest.raises(ValueError, match='держит'):
        PM.remove(['GE-Proton10-34'])
    with pytest.raises(ValueError, match='систем'):
        PM.remove(['proton-cachyos-slr'])
    assert trashed == ['GE-Proton11-9-x86_64']


def test_alerts_are_stable_ids_for_new_releases(steam, monkeypatch):
    from gamesmith import protonman as PM
    _root, compat, _system = steam
    _build(compat, 'GE-Proton11-9-x86_64')
    monkeypatch.setattr(PM, 'fetch_json', _fetch)
    PM.check(now=1000.0)
    alerts = PM.alerts()
    ids = [a['id'] for a in alerts]
    assert 'proton:GE-Proton11-17' in ids
    assert all(a['created'] == 1000 for a in alerts)
    PM.check(now=5000.0)
    assert {a['created'] for a in PM.alerts()} == {1000}


def test_auto_update_starts_job_only_when_owner_allowed(steam, monkeypatch):
    from gamesmith import protonman as PM
    _root, compat, _system = steam
    _build(compat, 'GE-Proton11-9-x86_64')
    monkeypatch.setattr(PM, 'fetch_json', _fetch)
    started = []
    monkeypatch.setattr(PM, 'start_job', lambda fam, tag: started.append((fam, tag)) or {'state': 'running'})
    PM.check(now=1.0)
    assert started == []
    PM.set_auto(True)
    PM.check(now=2.0)
    assert started == [('ge', 'GE-Proton11-17')]


def test_system_package_of_same_version_is_not_offered_again(steam, monkeypatch):
    from gamesmith import protonman as PM
    _root, compat, system = steam
    pkg = _build(system, 'proton-cachyos-slr')
    (pkg / 'version').write_text('1792530497 cachyos-11.0-20261015-slr\n')
    _build(compat, 'GE-Proton11-17')
    monkeypatch.setattr(PM, 'fetch_json', _fetch)
    assert PM.status()['updates'] == []


def test_uninstalled_steam_games_do_not_hold_builds(steam, monkeypatch):
    """Ignore stale Proton settings for games that are no longer installed."""
    from gamesmith import protonman as PM
    from gamesmith import steam as ST
    root, compat, _system = steam
    _build(compat, 'GE-Proton10-34')
    _build(compat, 'GE-Proton11-17')
    _mapping(root, {'747200': 'GE-Proton10-34', '2237970': 'GE-Proton11-17'})
    monkeypatch.setattr(ST, 'installed', lambda: [{'appid': '2237970', 'name': 'Darkest', 'root': '/g/d'}])
    monkeypatch.setattr(PM, 'fetch_json', _fetch)
    by = {b['name']: b for b in PM.status()['installed']}
    assert by['GE-Proton10-34']['held_by'] == [] and by['GE-Proton10-34']['removable']
    assert by['GE-Proton11-17']['held_by'] == ['Steam: Darkest']


def test_cli_proton_status_auto_and_remove(steam, monkeypatch, capsys):
    import json

    from gamesmith import cli
    from gamesmith import protonman as PM
    _root, compat, _system = steam
    _build(compat, 'GE-Proton11-9-x86_64')
    monkeypatch.setattr(PM, 'fetch_json', _fetch)
    monkeypatch.setattr(PM, '_trash', lambda path: None)
    assert cli.main(['proton', 'status']) == 0
    assert json.loads(capsys.readouterr().out)['updates'][0]['tag'] == 'GE-Proton11-17'
    assert cli.main(['proton', 'auto', '--on']) == 0 and PM.status()['auto'] is True
    capsys.readouterr()
    assert cli.main(['proton', 'remove', '--names', 'Proton 9.0']) == 2
    assert cli.main(['proton', 'remove', '--names', 'GE-Proton11-9-x86_64']) == 0


def test_free_custom_build_older_than_system_package_is_cleanup(steam, monkeypatch):

    from gamesmith import protonman as PM
    _root, compat, system = steam
    pkg = _build(system, 'proton-cachyos-slr')
    (pkg / 'version').write_text('1792530497 cachyos-11.0-20261015-slr\n')
    _build(compat, 'proton-cachyos-11.0-20261005-slr-x86_64')
    _build(compat, 'GE-Proton11-17')
    monkeypatch.setattr(PM, 'fetch_json', _fetch)
    assert [c['name'] for c in PM.status()['cleanup']] == ['proton-cachyos-11.0-20261005-slr-x86_64']
