"""Identify Godot engines and read game resource packs."""
import glob
import os
import platform
import re
import shutil
import struct

from gamesmith import net, paths

MAGIC = b'GDPC'
PACK_DIR_ENCRYPTED = 1
PACK_REL_FILEBASE = 2
FILE_ENCRYPTED = 1


def detect_version(path):
    """Extract the engine version from the executable or resource pack."""
    pat_full = re.compile(rb'(\d+\.\d+(?:\.\d+)?)\.(stable|beta\d*|rc\d*|dev\d*)')
    pat_soft = re.compile(rb'Godot Engine v?(\d+\.\d+(?:\.\d+)?)')
    soft = None
    try:
        with open(path, 'rb') as f:
            tail = b''
            while True:
                chunk = f.read(8 * 1024 * 1024)
                if not chunk:
                    break
                blob = tail + chunk
                m = pat_full.search(blob)
                if m:
                    return m.group(1).decode(), m.group(2).decode()
                if soft is None:
                    m2 = pat_soft.search(blob)
                    if m2:
                        soft = m2.group(1).decode()
                tail = blob[-64:]
    except OSError:
        return None
    return (soft, 'stable') if soft else None


def read_pck(path, limit=None):
    """Read the resource pack directory."""
    with open(path, 'rb') as f:
        head = f.read(4)
        embedded = False
        if head != MAGIC:
            f.seek(-12, os.SEEK_END)
            tail = f.read(12)
            if tail[8:12] != MAGIC:
                raise ValueError('не архив Godot')
            size = struct.unpack('<Q', tail[0:8])[0]
            f.seek(-(size + 12), os.SEEK_END)
            start = f.tell()
            if f.read(4) != MAGIC:
                raise ValueError('повреждённый встроенный архив')
            embedded = True
        else:
            start = 0

        fmt = struct.unpack('<I', f.read(4))[0]
        vmaj, vmin, vpatch = struct.unpack('<III', f.read(12))
        pack_flags, file_base, dir_ofs = 0, 0, None
        if fmt >= 2:
            pack_flags, file_base = struct.unpack('<IQ', f.read(12))
        if fmt >= 3:
            dir_ofs = struct.unpack('<Q', f.read(8))[0]
        f.read(16 * 4)

        info = {'format': fmt, 'godot': f'{vmaj}.{vmin}.{vpatch}',
                'embedded': embedded, 'dir_encrypted': bool(pack_flags & PACK_DIR_ENCRYPTED),
                'files': [], 'encrypted_files': 0, 'count': 0}
        if info['dir_encrypted']:
            return info

        if dir_ofs is not None:
            f.seek(start + dir_ofs)
        count = struct.unpack('<I', f.read(4))[0]
        info['count'] = count

        if fmt < 2:
            base = start
        else:
            base = file_base + (start if pack_flags & PACK_REL_FILEBASE else 0)
        take = count if limit is None else min(count, limit)
        for i in range(count):
            plen = struct.unpack('<I', f.read(4))[0]
            raw = f.read(plen)
            ofs, size = struct.unpack('<QQ', f.read(16))
            f.read(16)
            flags = struct.unpack('<I', f.read(4))[0] if fmt >= 2 else 0
            if flags & FILE_ENCRYPTED:
                info['encrypted_files'] += 1
            if i < take:
                name = raw.split(b'\x00')[0].decode('utf-8', 'replace')
                info['files'].append({'path': name, 'ofs': ofs + base,
                                      'size': size, 'enc': bool(flags & FILE_ENCRYPTED)})
        return info


def read_file(pck_path, info, entry):
    """Read an unencrypted file from a resource pack."""
    if entry.get('enc'):
        return None
    with open(pck_path, 'rb') as f:
        f.seek(entry['ofs'])
        return f.read(entry['size'])


def _variant(buf):
    """Decode basic Godot boolean, integer, float and string values."""
    if len(buf) < 4:
        return None
    head = struct.unpack('<I', buf[:4])[0]
    kind, wide = head & 0xFF, bool(head & (1 << 16))
    body = buf[4:]
    try:
        if kind == 1:
            return struct.unpack('<I', body[:4])[0] != 0
        if kind == 2:
            return struct.unpack('<q' if wide else '<i', body[:8 if wide else 4])[0]
        if kind == 3:
            return struct.unpack('<d' if wide else '<f', body[:8 if wide else 4])[0]
        if kind == 4:
            n = struct.unpack('<I', body[:4])[0]
            return body[4:4 + n].decode('utf-8', 'replace')
    except struct.error:
        return None
    return None


def parse_project_binary(data):
    """Read ECFG project settings from project.binary."""
    if not data or data[:4] != b'ECFG':
        return {}
    out = {}
    try:
        count = struct.unpack('<I', data[4:8])[0]
        pos = 8
        for _ in range(count):
            klen = struct.unpack('<I', data[pos:pos + 4])[0]
            pos += 4
            key = data[pos:pos + klen].decode('utf-8', 'replace')
            pos += klen
            vlen = struct.unpack('<I', data[pos:pos + 4])[0]
            pos += 4
            out[key] = _variant(data[pos:pos + vlen])
            pos += vlen
    except struct.error:
        pass
    return out


def project_settings(path):
    """Find project settings in a standalone or embedded resource pack."""
    try:
        info = read_pck(path)
    except (OSError, ValueError, struct.error):
        return {}
    entry = next((e for e in info['files']
                  if e['path'].replace('res://', '').lstrip('/') == 'project.binary'), None)
    if not entry:
        return {}
    try:
        return parse_project_binary(read_file(path, info, entry))
    except OSError:
        return {}


def _safe_dir_name(name, allow_paths=False):
    """Convert a Godot project name to its directory name."""
    s = str(name or '').replace('\\', '/').strip()
    for ch in ':*?"<>|':
        s = s.replace(ch, '-')
    if allow_paths:
        while '../' in s or './' in s:
            s = s.replace('../', '/').replace('./', '/')
        s = s.strip('/')
    else:
        s = s.replace('/', '-')
    return s.strip()


def user_dir(settings, data_home=None, godot_dir='godot'):
    """Resolve user:// according to Godot project settings."""
    data_home = data_home or paths.xdg_data_home()
    name = _safe_dir_name(settings.get('application/config/name') or '')
    if not name:
        return None
    if settings.get('application/config/use_custom_user_dir'):
        custom = _safe_dir_name(settings.get('application/config/custom_user_dir_name') or '',
                                allow_paths=True) or name
        return os.path.join(data_home, custom)
    return os.path.join(data_home, godot_dir, 'app_userdata', name)


def wine_appdata(prefix):
    """Locate AppData inside a Wine or Proton prefix."""
    for user in ('steamuser', os.environ.get('USER', ''), '*'):
        if not user:
            continue
        hits = glob.glob(os.path.join(glob.escape(prefix), 'drive_c', 'users', user, 'AppData', 'Roaming'))
        if hits:
            return hits[0]
    return os.path.join(prefix, 'drive_c', 'users', 'steamuser', 'AppData', 'Roaming')


def is_csharp(root):
    """Check for .NET assemblies requiring the C# version of Godot."""
    return bool(glob.glob(os.path.join(glob.escape(root), 'data_*', '*.dll'))
                or glob.glob(os.path.join(glob.escape(root), 'data_*', '**', 'GodotSharp.dll'),
                             recursive=True))


RELEASE = 'https://github.com/godotengine/godot/releases/download/{tag}/{asset}'


def runtime_dir():
    return os.path.join(paths.runtimes_dir(), 'godot')


def _tag(version, channel='stable'):
    """Format a release tag such as 4.4-stable."""
    return f'{version}-{channel}'


def _assets(version, channel='stable'):
    """List possible platform archive names across Godot versions."""
    tag = _tag(version, channel)
    m = platform.machine().lower()
    major = int(re.match(r'\d+', version).group()) if re.match(r'\d+', version) else 4
    if major >= 4:
        suffix = {'x86_64': ['linux.x86_64'], 'amd64': ['linux.x86_64'],
                  'aarch64': ['linux.arm64'], 'arm64': ['linux.arm64'],
                  'i686': ['linux.x86_32'], 'i386': ['linux.x86_32']}.get(m, [])
    else:
        suffix = {'x86_64': ['x11.64', 'linux.x86_64'], 'amd64': ['x11.64', 'linux.x86_64'],
                  'i686': ['x11.32'], 'i386': ['x11.32']}.get(m, [])
    return tag, [f'Godot_v{tag}_{s}.zip' for s in suffix]


def installed_engines():
    out = {}
    for base in paths.runtime_search_dirs():
        for p in glob.glob(os.path.join(base, 'godot', '*', 'godot')):
            out.setdefault(os.path.basename(os.path.dirname(p)), p)
    return out


def ensure_engine(version, channel='stable', on_step=None, progress=None):
    """Find or download a matching native Godot engine."""
    def say(text, frac=None):
        if progress:
            progress(text, frac)
        elif on_step:
            on_step(text)

    tag, assets = _assets(version, channel)
    have = installed_engines()
    if tag in have:
        return have[tag]
    if not assets:
        raise RuntimeError(f'Godot {version} не выпускается для процессора {platform.machine()}')

    rdir = paths.ensure(runtime_dir())
    dest = os.path.join(rdir, tag)
    zip_path = dest + '.zip'
    last = None
    for asset in assets:
        say(f'качаю движок Godot {tag}…')
        try:
            net.download(RELEASE.format(tag=tag, asset=asset), zip_path,
                         progress=lambda d, t: say(
                             f'качаю движок Godot {tag}… {d / 2**20:.0f}'
                             + (f' из {t / 2**20:.0f} МБ' if t else ' МБ'),
                             (d / t) if t else None))
            break
        except net.DownloadError as e:
            last = e
    else:
        raise RuntimeError(f'не удалось скачать Godot {tag}: {last}')

    tmp = dest + '.unpack'
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        net.extract_zip(zip_path, tmp)
        inner = [p for p in glob.glob(os.path.join(tmp, '**', 'Godot_v*'), recursive=True)
                 if os.path.isfile(p)]
        if not inner:
            raise RuntimeError('в архиве не нашлось бинарника движка')
        os.makedirs(dest, exist_ok=True)
        final = os.path.join(dest, 'godot')
        os.replace(inner[0], final)
        os.chmod(final, 0o755)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            os.remove(zip_path)
        except OSError:
            pass
    say(f'Godot {tag} готов', 1.0)
    return final


if __name__ == '__main__':
    import sys
    for root in sys.argv[1:]:
        print('════', os.path.basename(root))
        pcks = glob.glob(os.path.join(root, '*.pck'))
        exes = glob.glob(os.path.join(root, '*.exe')) + glob.glob(os.path.join(root, '*.x86_64'))
        target = pcks[0] if pcks else (exes[0] if exes else None)
        if not target:
            print('  ни архива, ни бинарника')
            continue
        v = detect_version(exes[0] if exes else target)
        print('  версия движка:', '.'.join(v) if v else 'не определилась')
        try:
            info = read_pck(target, limit=12)
        except Exception as e:
            print('  архив не прочитался:', e)
            continue
        print(f"  формат архива {info['format']}, собран Godot {info['godot']}, "
              f"файлов {info['count']}"
              + (', встроен в exe' if info['embedded'] else ''))
        if info['dir_encrypted']:
            print('  ОГЛАВЛЕНИЕ ЗАШИФРОВАНО — внутрь не заглянуть')
            continue
        print(f"  зашифрованных файлов: {info['encrypted_files']}")
        st = project_settings(target)
        if st:
            print('  проект:', st.get('application/config/name'), '→', user_dir(st))
        for e in info['files'][:10]:
            print(f"    {e['size']:>10}  {e['path']}")
