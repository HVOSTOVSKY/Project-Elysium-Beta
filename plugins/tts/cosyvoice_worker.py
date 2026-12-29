"""Load CosyVoice3 once and process studio requests over JSON."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path


def ensure_speech(seconds: float) -> None:
    if seconds < 0.25:
        raise ValueError("CosyVoice3 не смог использовать референс: получилась почти пустая речь. "
                         "Запиши 5–20 секунд чистого голоса и проверь расшифровку.")

def friendly_error(error: Exception) -> None:
    if "longer than 30s" in str(error):
        raise ValueError("Образец голоса должен быть короче 30 секунд. Выбери фрагмент в 5–20 секунд.") from error
    if "Kernel size" in str(error):
        raise ValueError("CosyVoice3 не смог построить речь по этому референсу. "
                         "Попробуй образец подлиннее и точную расшифровку через STT.") from error
    raise error

def split_points(energy: list[float]) -> list[int]:
    """Choose the lowest-energy boundary in a 100 ms window of 20 ms frames."""
    cuts = [0]
    while len(energy) - cuts[-1] > 1500:
        start = cuts[-1]
        cuts.append(min(range(start + 1050, start + 1401),
                        key=lambda i: (sum(energy[i-2:i+3]), abs(i-start-1300))))
    return [*cuts, len(energy)]

def convert(model, source: Path, sample: Path):
    import tempfile

    import torch
    import torchaudio
    from cosyvoice.utils.file_utils import load_wav

    audio = load_wav(str(source), 16000)
    if audio.size(1) > 120 * 16000:
        raise ValueError("Выбери до 120 секунд исходной речи")
    if audio.size(1) < 8000 or audio.abs().max() < 0.001:
        raise ValueError("Исходная речь слишком короткая или тихая")
    energy = torch.nn.functional.pad(audio, (0, -audio.size(1) % 320)).view(-1, 320).square().mean(1)
    cuts = split_points(energy.tolist())
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "part.wav"
        for a, b in zip(cuts, cuts[1:], strict=False):
            piece = audio[:, a*320:b*320]
            length = round(piece.size(1) * model.sample_rate / 16000)
            if piece.abs().max() < 0.001:
                yield torch.zeros(1, length)
                continue
            torchaudio.save(str(path), piece, 16000)
            parts = [row["tts_speech"].detach().cpu() for row in
                     model.inference_vc(str(path), str(sample), stream=False)]
            if not parts:
                raise ValueError("Не удалось заменить голос в одном из фрагментов")
            result = torch.cat(parts, dim=1).clone()
            if abs(length-result.size(1)) > model.sample_rate:
                raise ValueError("Длина результата разошлась с исходной речью более чем на секунду")
            fade = min(result.size(1)//2, model.sample_rate//200)
            if fade:
                result[:, :fade] *= torch.linspace(0, 1, fade)
                result[:, -fade:] *= torch.linspace(1, 0, fade)
            yield torch.nn.functional.pad(result, (0, max(0, length-result.size(1))))

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--threads", type=int, default=6)
    parser.add_argument("--cpu", action="store_true")
    args = parser.parse_args()
    if args.cpu:
        os.environ["CUDA_VISIBLE_DEVICES"] = ""
    sys.path.insert(0, str(args.root))
    sys.path.append(str(args.root / "third_party" / "Matcha-TTS"))

    proto = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr

    import torch
    import torchaudio
    from cosyvoice.cli.cosyvoice import AutoModel

    torch.set_num_threads(max(1, args.threads))
    began = time.monotonic()
    model = AutoModel(model_dir=str(args.model))
    proto.write(json.dumps({"ready": True, "load": round(time.monotonic() - began, 2)}) + "\n")

    for line in sys.stdin:
        if not line.strip():
            continue
        ask = {}
        try:
            ask = json.loads(line)
            operation = str(ask.get("op") or "speak")
            sample = Path(str(ask["sample"]))
            out = Path(str(ask["out"]))
            if not sample.is_file():
                raise ValueError("образец голоса не найден")
            segments = []
            if operation == "revoice":
                source = Path(str(ask["source"]))
                if not source.is_file():
                    raise ValueError("исходная запись не найдена")
                segments.extend(convert(model, source, sample))
            else:
                text = str(ask["text"]).strip()
                prompt = str(ask["prompt_text"]).strip()
                if not text or len(text) > 20_000:
                    raise ValueError("пустой или слишком длинный текст")
                if not prompt:
                    raise ValueError("нужен точный текст образца")
                speed = max(0.5, min(2.0, float(ask.get("speed") or 1.0)))
                instruction = str(ask.get("instruction") or "").strip()
                if instruction:
                    full_prompt = ("You are a helpful assistant. " + instruction
                                   + "<|endofprompt|>")
                    for result in model.inference_instruct2(
                            text, full_prompt, str(sample), stream=False, speed=speed):
                        segments.append(result["tts_speech"])
                else:
                    full_prompt = "You are a helpful assistant.<|endofprompt|>" + prompt
                    for result in model.inference_zero_shot(
                            text, full_prompt, str(sample), stream=False, speed=speed):
                        segments.append(result["tts_speech"])
            if not segments:
                raise RuntimeError("модель не вернула аудио")
            out.parent.mkdir(parents=True, exist_ok=True)
            speech = torch.cat(segments, dim=1)
            seconds = speech.shape[1] / model.sample_rate
            ensure_speech(seconds)
            torchaudio.save(str(out), speech, model.sample_rate)
            answer = {"id": ask.get("id"), "seconds": round(seconds, 2),
                      "segments": len(segments)}
        except Exception as error:
            try:
                friendly_error(error)
            except Exception as friendly:
                answer = {"id": ask.get("id") if isinstance(ask, dict) else None,
                          "error": f"{type(friendly).__name__}: {friendly}"[:500]}
        proto.write(json.dumps(answer, ensure_ascii=False) + "\n")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
