"""Resolve GigaAM weights consistently for the installer and Russian profiles."""

import re
from dataclasses import dataclass
from pathlib import Path

_FACTORY = re.compile(r"v[123]_(?:ctc|rnnt)|v3_e2e_(?:ctc|rnnt)|multilingual_(?:large_)?ctc")


@dataclass(frozen=True)
class Checkpoint:
    argument: str
    path: Path
    local: bool

    def missing(self) -> Path | None:
        required = [self.path]
        if self.argument == "v1_rnnt" or self.argument.startswith("v3_e2e_"):
            required.append(self.path.with_name(self.argument + "_tokenizer.model"))
        for path in required:
            try:
                if not path.is_file() or not path.stat().st_size:
                    return path
            except OSError:
                return path
        return None


def resolve(value: str, cache: Path) -> Checkpoint:
    name = value or "v3_e2e_rnnt"
    if name.endswith(".ckpt"):
        path = Path(name).expanduser().absolute()
        # Passing a stock filename directly would select the fine-tune loader.
        argument = path.stem if _FACTORY.fullmatch(path.stem) else str(path)
        return Checkpoint(argument, path, True)
    if name in {"ctc", "rnnt", "e2e_ctc", "e2e_rnnt"}:
        name = "v3_" + name
    if not re.fullmatch(r"[a-zA-Z0-9_]+", name):
        raise ValueError("Expected a GigaAM name or a local .ckpt file")
    return Checkpoint(name, cache / (name + ".ckpt"), False)


def installed_checkpoint(value: str) -> Path | None:
    """Only discover complete factory models. Fine-tunes require an explicit path."""
    item = resolve(value, Path.home() / ".cache" / "gigaam")
    if item.local:
        if missing := item.missing():
            raise ValueError(f"GigaAM: missing or empty file {missing}")
        return item.path
    if _FACTORY.fullmatch(item.argument) and item.missing() is None:
        return item.path
    return None
