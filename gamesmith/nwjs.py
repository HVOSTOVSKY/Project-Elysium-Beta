"""Manage NW.js runtimes for RPG Maker MV and MZ."""
import glob
import os
import platform
import re
import shutil

from gamesmith import net, paths

VERSIONS_URL = 'https://nwjs.io/versions.json'
TARBALL = 'https://dl.nwjs.io/v{ver}/nwjs-{flavor}v{ver}-linux-{arch}.tar.gz'
FALLBACK_VERSION = '0.92.0'


def _vkey(v):
    """Compare numeric version components so 0.116.0 follows 0.48.4."""
    return tuple(int(x) if x.isdigit() else 0 for x in re.split(r'[.-]', v))


def arch():
    m = platform.machine().lower()
    return {'x86_64': 'x64', 'amd64': 'x64', 'i686': 'ia32', 'i386': 'ia32'}.get(m)


def supported():
    return arch() is not None


def builds():
    """List downloaded NW.js builds, newest first."""
    out, seen = [], set()
    for base in paths.runtime_search_dirs():
        for d in glob.glob(os.path.join(base, 'nwjs-*')):
            nw = os.path.join(d, 'nw')
            if not os.path.isfile(nw) or os.path.realpath(d) in seen:
                continue
            seen.add(os.path.realpath(d))
            m = re.search(r'-v(\d+\.\d+\.\d+)', os.path.basename(d))
            if not m:
                continue
            out.append({'path': nw, 'dir': d, 'version': m.group(1),
                        'sdk': 'sdk' in os.path.basename(d)})
    return sorted(out, key=lambda b: (_vkey(b['version']), b['sdk']), reverse=True)


def pick(version=None):
    have = builds()
    if not have:
        return None
    return next((b for b in have if b['version'] == version), have[0])


def latest_version():
    """Read the latest stable version from nwjs.io."""
    try:
        data = net.fetch_json(VERSIONS_URL, timeout=10)
        ver = data.get('stable') or data.get('latest') or ''
        ver = ver.lstrip('v')
        if re.fullmatch(r'\d+\.\d+\.\d+', ver):
            return ver
    except net.DownloadError:
        pass
    return FALLBACK_VERSION


def ensure(version=None, sdk=True, progress=None):
    """Resolve or download the requested or latest NW.js executable."""
    say = progress or (lambda *_: None)
    b = pick(version)
    if b and (version is None or b['version'] == version):
        return b['path']
    a = arch()
    if not a:
        raise RuntimeError('NW.js выпускается только для процессоров x86 — '
                           'на этой машине RPG Maker MV/MZ нативно не запустить')
    say('узнаю актуальную версию NW.js…', None)
    ver = version or latest_version()
    flavor = 'sdk-' if sdk else ''
    name = f'nwjs-{flavor}v{ver}-linux-{a}'
    base = paths.ensure(paths.runtimes_dir())
    dest = os.path.join(base, name)
    if os.path.isfile(os.path.join(dest, 'nw')):
        return os.path.join(dest, 'nw')

    tarball = os.path.join(base, name + '.tar.gz')

    def on_bytes(done, total):
        if total:
            say(f'качаю NW.js {ver}… {done / 2**20:.0f} из {total / 2**20:.0f} МБ', done / total)
        else:
            say(f'качаю NW.js {ver}… {done / 2**20:.0f} МБ', None)

    net.download(TARBALL.format(ver=ver, flavor=flavor, arch=a), tarball, progress=on_bytes)
    say('распаковываю NW.js…', None)
    tmp = dest + '.unpack'
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        net.extract_tar(tarball, tmp)
        inner = os.path.join(tmp, name)
        src = inner if os.path.isdir(inner) else tmp
        if not os.path.isfile(os.path.join(src, 'nw')):
            raise RuntimeError('в архиве NW.js не нашлось бинарника nw')
        shutil.rmtree(dest, ignore_errors=True)
        os.replace(src, dest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            os.remove(tarball)
        except OSError:
            pass
    nw = os.path.join(dest, 'nw')
    os.chmod(nw, 0o755)
    say(f'NW.js {ver} готов', 1.0)
    return nw
