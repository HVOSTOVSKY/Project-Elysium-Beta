"""Manage VCSL locally from the source tree."""

import argparse
import hashlib
import tarfile
from http.client import HTTPException
from pathlib import Path

from ely.kernel.config import profile_home
from ely.studio import samples
from ely.studio.samples import install as install

INDEX = Path(__file__).resolve().parents[1] / "resources/daw/vcsl"


def manifest():
    return samples.manifest((INDEX / "files.json").read_bytes())


def instruments():
    return samples.instruments((INDEX / "instruments.json").read_bytes())


def main():
    parser = argparse.ArgumentParser(description="Install the VCSL library for the DAW preview")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--download", action="store_true")
    mode.add_argument("--source", type=Path, help="Existing VCSL folder or upstream tar.gz")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    try:
        index = manifest()
        maps = instruments()
        home = profile_home()
        target = home / "music/samples/VCSL"
        print(len(index) - 1, "samples,", len(maps), "instruments,", sum(v[0] for v in index.values()), "bytes,", target, flush=True)
        if args.verify:
            for name, (size, digest) in index.items():
                path = target / name
                with path.open("rb") as f:
                    if path.stat().st_size != size or hashlib.file_digest(f, "sha256").hexdigest() != digest:
                        raise ValueError(f"Verification failed: {name}")
            for name, text in maps.items():
                if (target / name).read_bytes() != text.encode():
                    raise ValueError(f"Changed mapping: {name}")
            print("Verified")
        elif args.source is not None or args.download:
            print("Installed", install(home, index, args.source, maps))
    except (OSError, HTTPException, ValueError, tarfile.TarError, EOFError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
