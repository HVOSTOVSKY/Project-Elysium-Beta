import http.server
import io
import os
import tarfile
import threading
import zipfile
from pathlib import Path

import pytest

from gamesmith import net, paths


def test_xdg_dirs_respected(isolated_home):
    assert paths.config_dir() == str(isolated_home / 'config' / 'gamesmith')
    assert paths.data_dir() == str(isolated_home / 'data' / 'gamesmith')
    assert paths.runtimes_dir().startswith(paths.data_dir())
    assert paths.logs_dir().startswith(str(isolated_home / 'state'))


def test_relative_xdg_ignored(monkeypatch):
    monkeypatch.setenv('XDG_CONFIG_HOME', 'relative/path')
    assert Path(paths.config_dir()).is_absolute()


def test_portable_home(monkeypatch, tmp_path):
    monkeypatch.setenv('GAMESMITH_HOME', str(tmp_path / 'portable'))
    assert paths.config_dir() == str(tmp_path / 'portable' / 'config')
    assert paths.data_dir() == str(tmp_path / 'portable' / 'data')


@pytest.mark.parametrize('name,expected', [
    ('Game: Part 1/2', 'Game_ Part 1_2'), ('..hidden', 'hidden'), ('', 'game'), ('ok', 'ok')])
def test_safe_name(name, expected):
    assert paths.safe_name(name) == expected


def test_atomic_write(tmp_path):
    p = tmp_path / 'a' / 'b.json'
    paths.atomic_write(str(p), 'x')
    paths.atomic_write(str(p), 'y')
    assert p.read_text() == 'y'
    assert not [f for f in p.parent.iterdir() if '.tmp' in f.name]


@pytest.mark.parametrize('rel', ['../evil', '/etc/passwd', 'a/../../evil', 'C:/x', '..\\evil'])
def test_safe_join_rejects_escape(tmp_path, rel):
    assert net.safe_join(str(tmp_path), rel) is None


def test_safe_join_allows_inside(tmp_path):
    assert net.safe_join(str(tmp_path), 'a/b/../c') == str(tmp_path / 'a' / 'c')


def test_extract_zip_skips_traversal(tmp_path):
    z = tmp_path / 'x.zip'
    with zipfile.ZipFile(z, 'w') as f:
        f.writestr('good/file.txt', 'ok')
        f.writestr('../evil.txt', 'bad')
        f.writestr('/abs.txt', 'bad')
    out = tmp_path / 'out'
    written = net.extract_zip(str(z), str(out))
    assert (out / 'good' / 'file.txt').read_text() == 'ok'
    assert not (tmp_path / 'evil.txt').exists()
    assert len(written) == 1


def test_extract_tar_skips_traversal_and_bad_links(tmp_path):
    t = tmp_path / 'x.tar.gz'
    with tarfile.open(t, 'w:gz') as tf:
        for name, data in (('pkg/nw', b'#!/bin/sh\n'), ('../evil', b'bad')):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755
            tf.addfile(info, io.BytesIO(data))
        link = tarfile.TarInfo('pkg/escape')
        link.type = tarfile.SYMTYPE
        link.linkname = '../../../etc/passwd'
        tf.addfile(link)
        ok = tarfile.TarInfo('pkg/lib')
        ok.type = tarfile.SYMTYPE
        ok.linkname = 'nw'
        tf.addfile(ok)
    out = tmp_path / 'out'
    net.extract_tar(str(t), str(out))
    assert os.access(out / 'pkg' / 'nw', os.X_OK)
    assert not (tmp_path / 'evil').exists()
    assert not os.path.lexists(out / 'pkg' / 'escape')
    assert (out / 'pkg' / 'lib').is_symlink()


@pytest.fixture
def http_dir(tmp_path):
    root = tmp_path / 'www'
    root.mkdir()

    class H(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(root), **kw)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield root, f'http://127.0.0.1:{srv.server_address[1]}'
    srv.shutdown()


@pytest.fixture(autouse=True)
def _no_proxy(monkeypatch):
    for v in ('http_proxy', 'HTTP_PROXY', 'https_proxy', 'HTTPS_PROXY', 'all_proxy', 'ALL_PROXY'):
        monkeypatch.delenv(v, raising=False)


def test_download_with_progress_and_checksum(http_dir, tmp_path):
    root, url = http_dir
    (root / 'f.bin').write_bytes(b'x' * 300_000)
    seen = []
    dest = net.download(f'{url}/f.bin', str(tmp_path / 'd' / 'f.bin'), progress=lambda d, t: seen.append((d, t)))
    assert Path(dest).stat().st_size == 300_000
    assert seen[-1] == (300_000, 300_000)
    with pytest.raises(net.DownloadError):
        net.download(f'{url}/f.bin', str(tmp_path / 'd2' / 'f.bin'), sha='0' * 64)
    assert not (tmp_path / 'd2' / 'f.bin').exists()
    assert not (tmp_path / 'd2' / 'f.bin.part').exists()


def test_download_404(http_dir, tmp_path):
    _root, url = http_dir
    with pytest.raises(net.DownloadError):
        net.download(f'{url}/missing', str(tmp_path / 'm'))


def test_nwjs_ensure_from_local_mirror(http_dir, monkeypatch):
    from gamesmith import nwjs
    root, url = http_dir
    name = 'nwjs-sdk-v0.99.1-linux-x64'
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as tf:
        info = tarfile.TarInfo(f'{name}/nw')
        data = b'#!/bin/sh\nexit 0\n'
        info.size, info.mode = len(data), 0o755
        tf.addfile(info, io.BytesIO(data))
    d = root / 'v0.99.1'
    d.mkdir()
    (d / f'{name}.tar.gz').write_bytes(buf.getvalue())
    monkeypatch.setattr(nwjs, 'TARBALL', url + '/v{ver}/nwjs-{flavor}v{ver}-linux-{arch}.tar.gz')
    monkeypatch.setattr(nwjs, 'arch', lambda: 'x64')
    msgs = []
    path = nwjs.ensure('0.99.1', progress=lambda t, f=None: msgs.append(t))
    assert os.access(path, os.X_OK)
    assert nwjs.pick()['version'] == '0.99.1'
    assert nwjs.ensure('0.99.1') == path
    assert any('качаю' in m for m in msgs)
