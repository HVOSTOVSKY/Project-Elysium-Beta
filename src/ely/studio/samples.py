"""Install verified WAV files and the VCSL license in the profile's music library."""

import hashlib
import json
import shutil
import tarfile
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import build_opener

from ..transport import SecureRedirect

COMMIT = "c1ea7bcc3c7309650ab0da9d15c9cd1fbc4a4c7e"
URL = f"https://codeload.github.com/sgossner/VCSL/tar.gz/{COMMIT}"
AUDIO_BYTES = 6_148_878_308
DIGEST = "d9059325a226b7a5b2988ab1682870e7e7c830dabf7c6ab65939161572b82db4"


def manifest(data):
    index = json.loads(data)
    canonical = json.dumps(index, sort_keys=True, separators=(",", ":")).encode()
    if hashlib.sha256(canonical).hexdigest() != DIGEST:
        raise ValueError("VCSL manifest mismatch")
    return index


def instruments(data):
    data = data.replace(b"\r\n", b"\n")
    if hashlib.sha256(data).hexdigest() != "3e42a712b105c44cbad94c4327946fc6e01309459107d66450745119d6c02b81":
        raise ValueError("VCSL mapping mismatch")
    return json.loads(data)


def copy_verified(stream, target, expected):
    size, digest = expected
    hasher = hashlib.sha256()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as out:
        while size:
            block = stream.read(min(size, 1024 * 1024))
            if not block:
                raise ValueError(f"Truncated file: {target.name}")
            hasher.update(block)
            out.write(block)
            size -= len(block)
        if stream.read(1) or hasher.hexdigest() != digest:
            raise ValueError(f"Unexpected size or digest: {target.name}")


def unpack(stream, stage, index):
    pending = dict(index)
    with tarfile.open(mode="r|gz", fileobj=stream) as archive:
        for item in archive:
            name = item.name.partition("/")[2]
            if name not in index:
                continue
            if name not in pending or not item.isfile() or item.size != index[name][0]:
                raise ValueError(f"Unexpected archive entry: {name}")
            with archive.extractfile(item) as sample:
                copy_verified(sample, stage / name, pending.pop(name))
    if pending:
        raise ValueError(f"Missing files: {len(pending)}")


def destination(home):
    root = home / "music/samples"
    if root.resolve() != home.resolve() / "music/samples":
        raise ValueError("Redirected sample directory")
    target = root / "VCSL"
    if target.exists() or target.is_symlink():
        raise FileExistsError(target)
    return target


def check_space(home, size):
    root = (home / "music/samples").resolve()
    while not root.exists() and root != root.parent:
        root = root.parent
    if shutil.disk_usage(root).free < size + 32 * 1024**2:
        raise OSError("Insufficient space for VCSL")


def install(home, index, source, maps=None):
    target = destination(home)
    root = target.parent
    check_space(home, sum(row[0] for row in index.values()))
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp) / "VCSL"
        if isinstance(source, Path) and source.is_dir():
            for name, expected in index.items():
                with (source / name).open("rb") as sample:
                    copy_verified(sample, stage / name, expected)
        elif isinstance(source, Path):
            with source.open("rb") as archive:
                unpack(archive, stage, index)
        elif source is None:
            with closing(build_opener(SecureRedirect()).open(URL, timeout=60)) as response:
                unpack(response, stage, index)
        else:
            unpack(source, stage, index)
        for name, text in (maps or {}).items():
            with (stage / name).open("xb") as output:
                output.write(text.encode())
        if target.exists() or target.is_symlink():
            raise FileExistsError(target)
        stage.rename(target)
    return target
