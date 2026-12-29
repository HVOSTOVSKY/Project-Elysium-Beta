"""test graphics."""
import json
import struct
from pathlib import Path

import pytest


def pe_with_imports(*dlls, delay=()):
    """Construct a minimal PE32+ fixture with normal and delayed imports."""
    dos = bytearray(64)
    dos[:2] = b'MZ'
    struct.pack_into('<I', dos, 0x3C, 0x40)
    coff = struct.pack('<HHIIIHH', 0x8664, 1, 0, 0, 0, 240, 0x22)
    opt = bytearray(240)
    struct.pack_into('<H', opt, 0, 0x20B)
    n_imp, n_del = len(dlls), len(delay)
    struct.pack_into('<II', opt, 112 + 8 * 1, 0x1000, 20 * (n_imp + 1))
    if delay:
        struct.pack_into('<II', opt, 112 + 8 * 13, 0x1100, 32 * (n_del + 1))
    sec = bytearray(40)
    sec[:6] = b'.idata'
    struct.pack_into('<IIII', sec, 8, 0x400, 0x1000, 0x400, 0x200)
    head = bytes(dos) + b'PE\0\0' + coff + bytes(opt) + bytes(sec)
    body = bytearray(0x400)
    names = 0x200
    for i, name in enumerate(dlls):
        struct.pack_into('<I', body, 20 * i + 12, 0x1000 + names)
        body[names:names + len(name)] = name.encode()
        names += 32
    for i, name in enumerate(delay):
        struct.pack_into('<I', body, 0x100 + 32 * i + 4, 0x1000 + names)
        body[names:names + len(name)] = name.encode()
        names += 32
    return head.ljust(0x200, b'\0') + bytes(body)


@pytest.fixture
def machine(tmp_path, monkeypatch):
    """Provide Vulkan layers, a protonfixes cache and a custom Proton build."""
    from gamesmith import graphics as G
    layers = tmp_path / 'layers'
    layers.mkdir()
    monkeypatch.setattr(G, 'LAYER_DIRS', (str(layers),))
    cache = tmp_path / 'pfx-cache'
    cache.mkdir()
    monkeypatch.setattr(G, 'UPSCALER_CACHE', str(cache))
    (cache / 'manifest.json').write_text(json.dumps({
        'dlss': [{'version': '310.9.16.0', 'version_number': 2, 'zip_file_size': 45_000_000,
                  'download_url': 'https://x/dlss_v310.xz'}],
        'dlss_d': [], 'dlss_g': [],
        'optiscaler': [{'version': '0.9.5', 'zip_file_size': 4_000_000, 'download_url': 'https://x/optiscaler_v0.9.5.tar.xz'}],
        'xess': [{'version': '2', 'version_number': 1, 'zip_file_size': 60_000_000, 'download_url': 'https://x/xess_v2.xz'}],
    }))
    proton = tmp_path / 'GE-Proton11-9'
    proton.mkdir()
    (proton / 'proton').write_text('env PROTON_DLSS_UPGRADE PROTON_USE_OPTISCALER PROTON_ENABLE_WAYLAND '
                                   'PROTON_XESS_UPGRADE PROTON_ENABLE_HDR\n')
    return {'layers': layers, 'cache': cache, 'proton': str(proton)}


SYS = {'gpu': {'vendor': 'nvidia', 'name': 'NVIDIA GeForce RTX 2070', 'proprietary': True},
       'session': {'wayland': True}}


def _game(tmp_path, engine='unreal', files=(), exe_imports=('d3d12.dll',), **extra):
    root = tmp_path / 'Game'
    (root / 'Proj' / 'Binaries' / 'Win64').mkdir(parents=True)
    (root / 'Proj' / 'Binaries' / 'Win64' / 'Proj-Win64-Shipping.exe').write_bytes(pe_with_imports(*exe_imports))
    for f in files:
        p = root / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b'x')
    return dict({'root': str(root), 'name': 'Game', 'engine': engine, 'run': 'proton', 'exes': []}, **extra)


def test_pe_imports_reads_import_and_delay_import(tmp_path):
    from gamesmith import graphics as G
    p = tmp_path / 'a.exe'
    p.write_bytes(pe_with_imports('KERNEL32.dll', 'd3d11.dll', delay=('d3d12.dll',)))
    assert G.pe_imports(str(p)) >= {'kernel32.dll', 'd3d11.dll', 'd3d12.dll'}
    (tmp_path / 'b.exe').write_bytes(b'not a pe')
    assert G.pe_imports(str(tmp_path / 'b.exe')) == set()


def test_scan_finds_upscalers_api_and_caches(tmp_path):
    from gamesmith import graphics as G
    game = _game(tmp_path, files=('Engine/Plugins/Runtime/Nvidia/DLSS/Binaries/ThirdParty/Win64/nvngx_dlss.dll',
                                  'Proj/Binaries/Win64/amd_fidelityfx_dx12.dll'))
    got = G.scan(game)
    assert set(got['upscalers']) == {'dlss', 'fsr3'}
    assert got['api'] == ['dx12'] and got['exe'].endswith('Shipping.exe')
    assert G.scan(game) == got


def test_fsr_only_game_gets_optiscaler_advice_with_download_size(tmp_path, machine):

    from gamesmith import graphics as G
    game = _game(tmp_path, files=('Proj/Binaries/Win64/ffx_fsr2_api_x64.dll',))
    ctx = G.context(game, SYS, machine['proton'])
    feats = {f['key']: f for f in G.features(ctx)}
    opti = feats['optiscaler']
    assert opti['enabled'] and 'DLSS' in opti['why'] and 'Советую' in opti['why']
    assert opti['auto'] is False and 'МБ' in opti['note']
    assert feats['dlss_upgrade']['enabled'] is False
    env, args = {}, []
    G.apply(ctx, {'optiscaler': True}, env, [], args, lambda *a: None)
    assert env['PROTON_USE_OPTISCALER'] == '1'


def test_cached_bundle_lets_automatics_switch_on(tmp_path, machine):
    from gamesmith import graphics as G
    for name in ('optiscaler_v0.9.5.tar.xz', 'dlss_v310.xz', 'xess_v2.xz'):
        (machine['cache'] / name).write_bytes(b'x')
    game = _game(tmp_path, files=('Proj/Binaries/Win64/libxess.dll',))
    ctx = G.context(game, SYS, machine['proton'])
    env, said = {}, []
    G.apply(ctx, {}, env, [], [], lambda what, why: said.append(what))
    assert env.get('PROTON_USE_OPTISCALER') == '1' and 'OptiScaler' in said


def test_dlss_upgrade_is_only_advice_on_turing_and_respects_owner(tmp_path, machine):
    from gamesmith import graphics as G
    for name in ('dlss_v310.xz',):
        (machine['cache'] / name).write_bytes(b'x')
    game = _game(tmp_path, files=('nvngx_dlss.dll',))
    ctx = G.context(game, SYS, machine['proton'])
    dlss = next(f for f in G.features(ctx) if f['key'] == 'dlss_upgrade')
    assert dlss['enabled'] and dlss['auto'] is False and '20-й серии' in dlss['why']
    env = {}
    G.apply(ctx, {'dlss_upgrade': True}, env, [], [], lambda *a: None)
    assert env == {'PROTON_DLSS_UPGRADE': '1'}
    ampere = dict(SYS, gpu=dict(SYS['gpu'], name='NVIDIA GeForce RTX 3080'))
    ctx = G.context(game, ampere, machine['proton'])
    env = {}
    G.apply(ctx, {}, env, [], [], lambda *a: None)
    assert env.get('PROTON_DLSS_UPGRADE') == '1'
    env = {}
    G.apply(ctx, {'dlss_upgrade': False}, env, [], [], lambda *a: None)
    assert 'PROTON_DLSS_UPGRADE' not in env


def test_flags_unknown_to_build_are_not_offered(tmp_path, machine):
    from gamesmith import graphics as G
    old = tmp_path / 'Proton 8.0'
    old.mkdir()
    (old / 'proton').write_text('PROTON_USE_WINED3D\n')
    game = _game(tmp_path, files=('nvngx_dlss.dll', 'ffx_fsr2_api_x64.dll'))
    feats = {f['key']: f for f in G.features(G.context(game, SYS, str(old)))}
    assert feats['optiscaler']['enabled'] is False and 'не знает' in feats['optiscaler']['note']
    assert feats['wayland']['enabled'] is False
    with pytest.raises(ValueError):
        G.validate(list(feats.values()), 'optiscaler', True)


def test_online_game_never_gets_optiscaler(tmp_path, machine):
    from gamesmith import graphics as G
    game = _game(tmp_path, files=('ffx_fsr2_api_x64.dll',), anticheat='Easy Anti-Cheat')
    opti = next(f for f in G.features(G.context(game, SYS, machine['proton'])) if f['key'] == 'optiscaler')
    assert opti['enabled'] is False and 'бан' in opti['why']


def test_framegen_layers_and_lossless_requirement(tmp_path, machine):
    from gamesmith import graphics as G
    for name in ('afmf-linux.json', 'VkLayer_LSFGVK_frame_generation.json', 'VkLayer_MAKO_render.json'):
        (machine['layers'] / name).write_text('{}')
    game = _game(tmp_path)
    ctx = G.context(game, SYS, machine['proton'])
    fg = next(f for f in G.features(ctx) if f['key'] == 'framegen')
    assert fg['options'] == [None, 'off', 'afmf', 'mako'] and 'Lossless.dll' in fg['note']
    assert G.effective(fg, {}) == 'off'
    env = {}
    G.apply(ctx, {'framegen': 'afmf'}, env, [], [], lambda *a: None)
    assert env == {'AFMF_ENABLE': '1'}


def test_render_mode_auto_for_steam_unreal_and_manual_override(tmp_path, machine):
    from gamesmith import graphics as G
    game = _game(tmp_path, ue_version='5.1', steam_appid='1623730')
    ctx = G.context(game, SYS, machine['proton'])
    args = ['-skip']
    G.apply(ctx, {}, {}, [], args, lambda *a: None)
    assert args == ['-skip', '-dx12']
    args = ['-dx12']
    G.apply(ctx, {'render': 'vulkan'}, {}, [], args, lambda *a: None)
    assert args == ['-vulkan']
    own = _game(tmp_path / 'own', ue_version='5.1')
    args = []
    G.apply(G.context(own, SYS, machine['proton']), {}, {}, [], args, lambda *a: None)
    assert args == []


def test_native_game_gets_layers_but_no_proton_flags(tmp_path, machine):
    from gamesmith import graphics as G
    (machine['layers'] / 'MangoHud.x86_64.json').write_text('{}')
    game = _game(tmp_path, run='native', files=('nvngx_dlss.dll',))
    keys = {f['key']: f for f in G.features(G.context(game, SYS, machine['proton']))}
    assert 'mangohud' in keys and 'wayland' not in keys and 'render' not in keys
    assert keys['dlss_upgrade']['enabled'] is False


def test_unity_api_comes_from_d3d12_folder_not_player_imports(tmp_path):
    """Avoid inferring all graphics APIs from UnityPlayer.dll imports."""
    from gamesmith import graphics as G
    root = tmp_path / 'U'
    root.mkdir()
    (root / 'UnityPlayer.dll').write_bytes(pe_with_imports('d3d12.dll', 'd3d11.dll', 'opengl32.dll'))
    (root / 'U.exe').write_bytes(pe_with_imports('KERNEL32.dll'))
    game = {'root': str(root), 'engine': 'unity', 'run': 'proton', 'exes': ['U.exe']}
    assert G.scan(game)['api'] == ['dx11']
    (root / 'D3D12').mkdir()
    (root / 'D3D12' / 'D3D12Core.dll').write_bytes(b'x')
    import os
    os.utime(root, (1, 1))
    assert G.scan(game)['api'] == ['dx12', 'dx11']


def test_steam_game_mangohud_goes_into_steam_env(tmp_path, machine):
    """Check that Steam receives MANGOHUD=1 for the frame counter."""
    from gamesmith import tuning as T
    (machine['layers'] / 'MangoHud.x86_64.json').write_text('{}')
    game = _game(tmp_path, steam_appid='42', engine='unity')
    r = T.make_recipe(game, dict(SYS, tools={}), {'mangohud': True})
    assert r.steam is not None and r.steam['env'].get('MANGOHUD') == '1'
    assert any('MangoHud' in what for what, _why in r.decisions)


def test_framegen_multiplier_and_vkbasalt_presets(tmp_path, machine, monkeypatch):

    from gamesmith import graphics as G
    for name in ('VkLayer_MAKO_render.json', 'vkBasalt.json'):
        (machine['layers'] / name).write_text('{}')
    shaders = tmp_path / 'reshade' / 'Shaders'
    shaders.mkdir(parents=True)
    (shaders / 'Vibrance.fx').write_text('//')
    monkeypatch.setattr(G, 'RESHADE', str(tmp_path / 'reshade'))
    ctx = G.context(_game(tmp_path), SYS, machine['proton'])
    feats = {f['key']: f for f in G.features(ctx)}
    assert feats['fg_mult']['options'] == [None, '2', '3', '4']
    assert feats['vkbasalt']['options'] == [None, 'off', 'own', 'cas', 'cas_smaa', 'vivid']
    env = {}
    G.apply(ctx, {'framegen': 'mako', 'fg_mult': '3', 'vkbasalt': 'vivid'}, env, [], [], lambda *a: None)
    assert env['ENABLE_MAKO'] == '1' and env['MAKO_MULTIPLIER'] == '3'
    conf = Path(env['VKBASALT_CONFIG_FILE']).read_text(encoding='utf-8')
    assert 'effects = cas:vibrance' in conf and str(shaders / 'Vibrance.fx') in conf
    env = {}
    G.apply(ctx, {'vkbasalt': 'own'}, env, [], [], lambda *a: None)
    assert env == {'ENABLE_VKBASALT': '1'}
