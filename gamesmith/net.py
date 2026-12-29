"""Download and unpack resources without external utilities."""
import hashlib
import json
import os
import shutil
import stat
import tarfile
import urllib.error
import urllib.request
import zipfile

from gamesmith import __version__

USER_AGENT = f'gamesmith/{__version__}'
CHUNK = 256 * 1024


class DownloadError(RuntimeError):
    pass


def _request(url, timeout):
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    return urllib.request.urlopen(req, timeout=timeout)  # noqa: S310 - Only fixed HTTPS endpoints are accepted


def fetch(url, timeout=20, limit=8 * 1024 * 1024):
    """Fetch a small response such as JSON or HTML in full."""
    try:
        with _request(url, timeout) as r:
            return r.read(limit)
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise DownloadError(f'{url}: {e}') from e


def fetch_json(url, timeout=20):
    try:
        return json.loads(fetch(url, timeout).decode('utf-8', 'replace'))
    except ValueError as e:
        raise DownloadError(f'{url}: ответ не JSON') from e


def exists(url, timeout=15):
    """Check remote file availability without downloading the full file."""
    req = urllib.request.Request(url, method='HEAD', headers={'User-Agent': USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
            return 200 <= r.status < 400
    except (urllib.error.URLError, OSError, ValueError):
        return False


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(CHUNK), b''):
            h.update(block)
    return h.hexdigest()


def download(url, dest, progress=None, sha=None, timeout=60):
    """Download to dest and report bytes received and the optional total."""
    if os.path.isfile(dest) and os.path.getsize(dest) > 0:
        if not sha or sha256(dest) == sha:
            return dest
    os.makedirs(os.path.dirname(dest) or '.', exist_ok=True)
    part = dest + '.part'
    try:
        with _request(url, timeout) as r, open(part, 'wb') as out:
            total = r.headers.get('Content-Length')
            total = int(total) if total and total.isdigit() else None
            done = 0
            while True:
                block = r.read(CHUNK)
                if not block:
                    break
                out.write(block)
                done += len(block)
                if progress:
                    progress(done, total)
        if total is not None and done != total:
            raise DownloadError(f'{url}: оборвалось на {done} из {total} байт')
    except (urllib.error.URLError, OSError, ValueError) as e:
        _unlink(part)
        raise DownloadError(f'не скачалось {url}: {e}') from e
    except BaseException:
        _unlink(part)
        raise
    if sha and sha256(part) != sha:
        _unlink(part)
        raise DownloadError(f'{url}: контрольная сумма не сошлась — файл подменён или повреждён')
    os.replace(part, dest)
    return dest


def _unlink(p):
    try:
        os.remove(p)
    except OSError:
        pass


def safe_join(base, rel):
    """Return an archive path inside the base directory or None for an unsafe path."""
    rel = rel.replace('\\', '/')
    if not rel or rel.startswith('/') or (len(rel) > 1 and rel[1] == ':'):
        return None
    out = os.path.normpath(os.path.join(base, rel))
    root = os.path.normpath(base)
    if out != root and not out.startswith(root + os.sep):
        return None
    return out


def extract_zip(zpath, dest, strip_top=False):
    """Extract a ZIP archive and return the paths written."""
    written = []
    with zipfile.ZipFile(zpath) as z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        top = ''
        if strip_top and infos:
            first = infos[0].filename.split('/')[0] + '/'
            if all(i.filename.startswith(first) for i in infos):
                top = first
        for info in infos:
            rel = info.filename[len(top):]
            out = safe_join(dest, rel)
            if not out:
                continue
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with z.open(info) as src, open(out, 'wb') as dst:
                shutil.copyfileobj(src, dst)
            mode = (info.external_attr >> 16) & 0o777
            if mode & 0o111:
                os.chmod(out, mode | stat.S_IRUSR | stat.S_IWUSR)
            written.append(out)
    return written


def extract_tar(tpath, dest):
    """Extract tar archives without external links or special files."""
    os.makedirs(dest, exist_ok=True)
    with tarfile.open(tpath) as t:
        for m in t.getmembers():
            out = safe_join(dest, m.name)
            if not out:
                continue
            if m.isdir():
                os.makedirs(out, exist_ok=True)
            elif m.issym() or m.islnk():
                target = m.linkname
                if os.path.isabs(target):
                    continue
                base = os.path.dirname(out) if m.issym() else dest
                resolved = os.path.normpath(os.path.join(base, target))
                root = os.path.normpath(dest)
                if not resolved.startswith(root + os.sep):
                    continue
                os.makedirs(os.path.dirname(out), exist_ok=True)
                if os.path.lexists(out):
                    os.remove(out)
                if m.issym():
                    os.symlink(target, out)
                elif os.path.exists(resolved):
                    shutil.copy2(resolved, out)
            elif m.isfile():
                os.makedirs(os.path.dirname(out), exist_ok=True)
                src = t.extractfile(m)
                if src is None:
                    continue
                with src, open(out, 'wb') as dst:
                    shutil.copyfileobj(src, dst)
                os.chmod(out, (m.mode & 0o755) | stat.S_IRUSR | stat.S_IWUSR)
    return dest
