"""Check the local speech engine against user-provided inputs."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--text", default="Привет! Это проверка синтеза речи.")
    parser.add_argument("--prompt-text", default="")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument(
        "--cpu", action="store_true", help="не трогать VRAM основной модели"
    )
    args = parser.parse_args()
    if args.reference.resolve() == args.out.resolve() or (
        args.out.exists()
        and args.reference.exists()
        and args.reference.samefile(args.out)
    ):
        raise ValueError("Choose an output separate from the reference recording")
    if args.cpu:
        os.environ["CUDA_VISIBLE_DEVICES"] = ""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from ely.paths import profile_home

    home = profile_home()
    root = home / "engines" / "CosyVoice"
    sys.path.insert(0, str(root))
    sys.path.append(str(root / "third_party/Matcha-TTS"))
    import torch
    import torchaudio
    from cosyvoice.cli.cosyvoice import AutoModel

    torch.set_num_threads(6)
    started = time.monotonic()
    model = AutoModel(model_dir=str(args.model))
    print(f"load_seconds={time.monotonic() - started:.2f}", flush=True)
    prompt = "You are a helpful assistant.<|endofprompt|>" + args.prompt_text
    segments = []
    for result in model.inference_zero_shot(
        args.text, prompt, str(args.reference), stream=False
    ):
        segments.append(result["tts_speech"])
    if not segments:
        raise RuntimeError("CosyVoice3 не вернул аудио")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    import numpy as np
    import soundfile

    with tempfile.TemporaryDirectory(dir=args.out.parent, prefix=".voice-") as folder:
        staged = Path(folder) / args.out.name
        torchaudio.save(str(staged), torch.cat(segments, dim=1), model.sample_rate)
        audio, rate = soundfile.read(str(staged))
        frames = len(audio)
        if (
            rate != model.sample_rate
            or rate <= 0
            or not np.isfinite(audio).all()
            or not np.any(audio)
        ):
            raise ValueError("Некорректная частота или пустой звуковой сигнал")
        staged.replace(args.out)
    print(
        f"generated={len(segments)}, frames={frames}, sample_rate={model.sample_rate}, "
        f"seconds={frames / model.sample_rate:.2f}, total_seconds={time.monotonic() - started:.2f}, out={args.out}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
