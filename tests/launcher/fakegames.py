"""Create minimal game fixtures for several engines."""
import json
import struct
from pathlib import Path


def _w(path, data=b''):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        target.write_bytes(data)
    else:
        target.write_text(data, encoding="utf-8")
    return path


def rpgm_mv(root, title='Тестовая MV', protected=False):
    www = Path(root) / 'www'
    _w(Path(www) / 'js' / 'rpg_core.js', '// core')
    _w(Path(www) / 'index.html',
       '<!DOCTYPE html><html><head><title>t</title></head><body>'
       '<script src="js/main.js"></script></body></html>')
    _w(Path(root) / 'package.json', json.dumps({
        'name': '', 'main': 'www/index.html', 'chromium-args': '--disable-devtools',
        'window': {'width': 816, 'height': 624}}))
    data = Path(www) / 'data'
    if protected:
        _w(Path(data) / 'System.json', json.dumps({'uid': 'x', 'bid': 'MV.1.6.2', 'data': 'AAAA'}))
        return root
    _w(Path(data) / 'System.json', json.dumps({
        'gameTitle': title, 'switches': ['', 'Дверь открыта', ''], 'variables': ['', 'Золото тайника'],
        'advanced': {'screenWidth': 816, 'screenHeight': 624},
        'terms': {'params': ['HP', 'MP']}}))
    _w(Path(data) / 'MapInfos.json', json.dumps([None, {'id': 1, 'name': 'Деревня', 'parentId': 0}]))
    _w(Path(data) / 'CommonEvents.json', json.dumps([None, {'id': 1, 'name': 'Сундук', 'list': [
        {'code': 401, 'parameters': ['Сундук открыт!']},
        {'code': 121, 'parameters': [1, 1, 0]},
        {'code': 122, 'parameters': [1, 1, 0, 0, 500]},
    ]}]))
    _w(Path(data) / 'Map001.json', json.dumps({'events': [None, {'id': 1, 'name': 'Страж', 'pages': [
        {'list': [{'code': 111, 'parameters': [0, 1, 0]},
                  {'code': 111, 'parameters': [1, 1, 0, 100, 1]},
                  {'code': 201, 'parameters': [0, 1, 5, 7]}]}]}]}))
    _w(Path(data) / 'Map002.json', '{битый json')
    for name, rows in (('Items.json', [None, {'id': 1, 'name': 'Зелье', 'description': 'лечит',
                                              'iconIndex': 3, 'price': 50}]),
                       ('Weapons.json', [None]), ('Armors.json', [None]), ('Skills.json', [None]),
                       ('Actors.json', [None, {'id': 1, 'name': 'Герой', 'nickname': ''}]),
                       ('Troops.json', [None])):
        _w(Path(data) / name, json.dumps(rows))
    return root


def rpgm_mz(root):
    _w(Path(root) / 'js' / 'rmmz_core.js', '// core')
    _w(Path(root) / 'index.html', '<html><body></body></html>')
    _w(Path(root) / 'package.json', json.dumps({'name': 'mz', 'main': 'index.html'}))
    _w(Path(root) / 'data' / 'System.json', json.dumps({'gameTitle': 'MZ', 'switches': [], 'variables': []}))
    return root


def renpy(root, linux=True):
    _w(Path(root) / 'game' / 'script.rpyc', b'\0')
    _w(Path(root) / 'renpy' / '__init__.py', '')
    if linux:
        _w(Path(root) / 'Game.sh', '#!/bin/sh\necho ok\n')
        _w(Path(root) / 'lib' / 'py3-linux-x86_64' / 'Game', b'\0')
    _w(Path(root) / 'Game.exe', b'MZ')
    return root


def unity(root, native=False, il2cpp=False):
    _w(Path(root) / 'Game_Data' / 'globalgamemanagers', b'\0' * 20 + b'2021.3.5f1' + b'\0' * 20)
    _w(Path(root) / 'Game.exe', b'MZ' + b'\0' * 4000)
    _w(Path(root) / 'UnityPlayer.dll', b'MZ')
    _w(Path(root) / 'UnityCrashHandler64.exe', b'MZ')
    if native:
        _w(Path(root) / 'Game.x86_64', b'\x7fELF')
    if il2cpp:
        _w(Path(root) / 'GameAssembly.dll', b'MZ')
    return root


def unreal(root, ver='5.1'):
    major, minor = ver.split('.')
    tag = f'++UE{major}+Release-{major}.{minor}'.encode('utf-16-le')
    _w(Path(root) / 'Proj' / 'Content' / 'Paks' / 'Proj-Windows.pak', b'\0')
    _w(Path(root) / 'Proj' / 'Binaries' / 'Win64' / 'Proj-Win64-Shipping.exe', b'MZ' + b'\0' * 100 + tag)
    _w(Path(root) / 'Proj.exe', b'MZ')
    return root


def kirikiri(root):
    _w(Path(root) / 'data.xp3', b'XP3')
    _w(Path(root) / 'game.exe', b'MZ')
    return root


def _pascal(s):
    b = s.encode()
    return struct.pack('<I', len(b)) + b


def _variant(v):
    if isinstance(v, bool):
        return struct.pack('<II', 1, int(v))
    if isinstance(v, int):
        return struct.pack('<Ii', 2, v)
    b = str(v).encode()
    pad = (4 - len(b) % 4) % 4
    return struct.pack('<II', 4, len(b)) + b + b'\0' * pad


def project_binary(settings):
    out = b'ECFG' + struct.pack('<I', len(settings))
    for k, v in settings.items():
        var = _variant(v)
        out += _pascal(k) + struct.pack('<I', len(var)) + var
    return out


def pck_bytes(files, version=(4, 2, 1), flags=0):
    """Build a Godot 4.0–4.3 format-2 archive with file-base-relative offsets."""
    entries = []
    for path, data in files.items():
        raw = path.encode()
        raw += b'\0' * ((4 - len(raw) % 4) % 4 or 4)
        entries.append((raw, data))
    head_len = 4 + 4 + 12 + 4 + 8 + 64 + 4
    dir_len = sum(4 + len(raw) + 8 + 8 + 16 + 4 for raw, _ in entries)
    file_base = head_len + dir_len
    head = b'GDPC' + struct.pack('<I', 2) + struct.pack('<III', *version)
    head += struct.pack('<IQ', flags, file_base) + b'\0' * 64 + struct.pack('<I', len(entries))
    body, directory, ofs = b'', b'', 0
    for raw, data in entries:
        directory += struct.pack('<I', len(raw)) + raw + struct.pack('<QQ', ofs, len(data)) + b'\0' * 16 \
            + struct.pack('<I', 0)
        body += data
        ofs += len(data)
    blob = head + directory + body
    assert len(head + directory) == file_base
    return blob


def godot(root, name='Моя игра', version='4.2.1', embedded=False, csharp=False, custom_dir=None):
    settings = {'application/config/name': name}
    if custom_dir:
        settings['application/config/use_custom_user_dir'] = True
        settings['application/config/custom_user_dir_name'] = custom_dir
    ver = tuple(int(x) for x in version.split('.'))
    pck = pck_bytes({'res://project.binary': project_binary(settings),
                     'res://icon.png': b'\x89PNG'}, ver + (0,) * (3 - len(ver)),
                    flags=2 if embedded else 0)
    exe_body = b'MZ' + b'\0' * 64 + f'Godot Engine v{version}.stable.official'.encode() + b'\0' * 64
    if embedded:
        _w(Path(root) / 'game.exe', exe_body + pck + struct.pack('<Q', len(pck)) + b'GDPC')
    else:
        _w(Path(root) / 'game.exe', exe_body)
        _w(Path(root) / 'game.pck', pck)
    if csharp:
        _w(Path(root) / 'data_Game_windows_x86_64' / 'GodotSharp.dll', b'MZ')
    return root


def library(base):
    """Build a survey library with a representative game for each engine."""
    games = {
        'Лесная сказка MV': rpgm_mv,
        'Neon Rain [v1.2]': rpgm_mz,
        'Summer Days': renpy,
        'Cave Story Unity': unity,
        'Planet Godot': godot,
        'Sky Unreal': unreal,
        'Old Novel': kirikiri,
    }
    out = []
    for name, fn in games.items():
        out.append(fn(str(Path(base) / name)))
    return out
