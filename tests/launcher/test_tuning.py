import copy
from pathlib import Path

import fakegames as F

from gamesmith import detect as D
from gamesmith import tuning as T


def _proton_game(tmp_path, engine='unity'):
    if engine == 'kirikiri':
        return D.detect(F.kirikiri(str(tmp_path / 'k')))
    return D.detect(F.unity(str(tmp_path / 'u')))


def test_proton_game_gets_gamescope_and_nvapi(tmp_path, sysinfo):
    g = _proton_game(tmp_path)
    r = T.make_recipe(g, sysinfo)
    assert r.wrap[:1] == ['gamescope']
    assert '-W' in r.wrap and '2560' in r.wrap
    assert r.env['PROTON_ENABLE_NVAPI'] == '1'
    assert r.pre == ['gamemoderun']


def test_nvidia_without_modeset_skips_gamescope(tmp_path, sysinfo):
    s = copy.deepcopy(sysinfo)
    s['nvidia_modeset'] = False
    r = T.make_recipe(_proton_game(tmp_path), s)
    assert r.wrap == []
    assert any('modeset' in w for w in r.warnings)


def test_missing_gamescope_hint_matches_distro(tmp_path, sysinfo):
    s = copy.deepcopy(sysinfo)
    s['tools']['gamescope'] = False
    r = T.make_recipe(_proton_game(tmp_path), s)
    assert any('sudo pacman -S gamescope' in w for w in r.warnings)


def test_integer_scaling_flags_new_and_old_gamescope(tmp_path, sysinfo):
    g = _proton_game(tmp_path, 'kirikiri')
    s = copy.deepcopy(sysinfo)
    s['primary'] = {'w': 1920, 'h': 1200}
    r = T.make_recipe(g, s)
    assert r.wrap[r.wrap.index('-S') + 1] == 'integer' and '-F' in r.wrap
    s['gamescope_features'] = ['--force-grab-cursor', '--integer-scale', '--nearest-neighbor-filter']
    r = T.make_recipe(g, s)
    assert '-i' in r.wrap and '-n' in r.wrap and '-S' not in r.wrap
    r = T.make_recipe(g, s, {'integer_scale': False})
    assert '-i' not in r.wrap


def test_overrides(tmp_path, sysinfo):
    g = _proton_game(tmp_path)
    r = T.make_recipe(g, sysinfo, {'gamescope': False, 'gamemode': False, 'mangohud': True})
    assert r.wrap == [] and 'gamemoderun' not in r.pre and 'mangohud' in r.pre
    r = T.make_recipe(g, sysinfo, {'fullscreen': False, 'grab_cursor': False, 'mangohud': True})
    assert '-f' not in r.wrap and '--force-grab-cursor' not in r.wrap and '--mangoapp' in r.wrap


def test_hybrid_offload(tmp_path, sysinfo):
    s = copy.deepcopy(sysinfo)
    s['gpu'].update(hybrid=True, offload='nvidia')
    r = T.make_recipe(D.detect(F.renpy(str(tmp_path / 'r'))), s)
    assert r.env['__NV_PRIME_RENDER_OFFLOAD'] == '1'
    s['gpu'].update(vendor='amd', proprietary=False, offload='mesa')
    r = T.make_recipe(D.detect(F.renpy(str(tmp_path / 'r2'))), s)
    assert r.env['DRI_PRIME'] == '1' and '__GLX_VENDOR_LIBRARY_NAME' not in r.env


def test_dxvk_prefers_discrete(sysinfo):
    s = copy.deepcopy(sysinfo)
    s['vulkan'] = [{'name': 'Intel UHD', 'type': 'integrated'}, {'name': 'RTX 4060', 'type': 'discrete'},
                   {'name': 'llvmpipe', 'type': 'cpu'}]
    assert T.dxvk_device(s) == 'RTX 4060'
    s['vulkan'] = [{'name': 'RTX 4060', 'type': 'discrete'}]
    assert T.dxvk_device(s) is None


def test_rpgm_native_rules(tmp_path, sysinfo):
    s = copy.deepcopy(sysinfo)
    s['userns_restricted'] = True
    r = T.make_recipe(D.detect(F.rpgm_mv(str(tmp_path / 'mv'))), s)
    assert '--force-device-scale-factor=1' in r.extra_args
    assert '--no-sandbox' in r.extra_args
    assert r.wrap == []
    assert any('NW.js' in w for w, _ in r.decisions)


def test_no_umu_no_wine_warns(tmp_path, sysinfo):
    s = copy.deepcopy(sysinfo)
    s['tools'].update({'umu-run': False, 'wine': False})
    r = T.make_recipe(_proton_game(tmp_path), s)
    assert any('umu-run' in w for w in r.warnings)


def test_steam_plan_compat_and_anticheat(tmp_path, sysinfo, monkeypatch):
    from gamesmith import steam as ST
    from gamesmith import steamrules as SR
    root = F.unity(str(tmp_path / 'sg'))
    (Path(root) / 'EasyAntiCheat').mkdir(parents=True)
    g = D.detect(root)
    g.update(steam_appid='42', run='steam')
    monkeypatch.setattr(ST, 'pick_proton', lambda: {'name': 'GE-Proton10-4', 'steam_name': 'GE-Proton10-4',
                                                    'path': '/x', 'kind': 'custom'})
    plan = SR.plan(g, sysinfo, '')
    assert plan['compat'] == 'GE-Proton10-4'
    assert plan['env']['PROTON_ENABLE_NVAPI'] == '1'
    assert any('Easy Anti-Cheat' in w for w in plan['warnings'])
    assert SR.plan(g, sysinfo, 'proton_9')['compat'] is None
    monkeypatch.setattr(ST, 'pick_proton', lambda: {'name': 'Proton 9.0', 'steam_name': None,
                                                    'path': '/y', 'kind': 'valve'})
    assert SR.plan(g, sysinfo, '')['compat'] is None
