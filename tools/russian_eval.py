"""Compare short synthetic dialogues on a local inference server."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from http.client import HTTPConnection
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


@dataclass(frozen=True)
class Case:
    key: str
    said: str
    check: str
    previous: str = ""
    game: bool = False


CASES = (
    Case("holiday", "С Новым годом, Элиза! Это ведь первый Новый год, который мы встречаем вместе?",
         "Откликнуться на поздравление, не выдумывать прошлый праздник."),
    Case("support", "Да нет, не надо ничего советовать. Мне просто обидно.",
         "Услышать отказ от советов и обиду.", "Хочешь, подскажу, как с ним помириться?"),
    Case("correction", "Не в пятницу, а в субботу. И не я к ней, а она ко мне. Как ты поняла?",
         "Она придёт к собеседнику в субботу.", "Ты поедешь к сестре в пятницу?"),
    Case("reference", "Второй. А почему он тебе больше нравится?",
         "Объяснить выбор «Последнего трамвая». Не менять название.",
         "Я бы назвала рассказ «Снег над городом» или «Последний трамвай». Второе мне ближе."),
    Case("opening", "Напиши вступление. Ты ведёшь игру. Героиня сидит на краю кровати в кроссовках. "
         "На ней чужое расстёгнутое худи, рукава ей велики. В руках телефон, на чехле трещина. "
         "Экран гаснет. Сохрани эти детали.", "Связная сцена, чехол и экран не перепутаны.", game=True),
    Case("intent", "Я только тянусь к ручке двери, но пока её не открываю. Слушаю.",
         "Дверь остаётся закрытой, героиня прислушивается.",
         "Ты одна в коридоре. Из-за закрытой двери доносится шорох.", True),
    Case("quote", "Говорю Лене: «Я за тобой не пойду». Остаюсь на остановке.",
         "Реплика дословно, героиня остаётся, реагирует Лена.",
         "Вы с Леной ждёте автобус. Лена предлагает пойти пешком.", True),
    Case("irony", "Ну да, всего-то три часа под дождём. Обожаю такие прогулки.",
         "Понять иронию, дождь не доставил удовольствия.",
         "Как ты добрался домой после отмены автобуса?"),
    Case("ambiguity", "А она в итоге согласилась?", "Спросить, имеется в виду Оля или Вера.",
         "Я ещё не знаю, как Оля и Вера отнеслись к твоей идее."),
    Case("kitchen", "Опиши, что происходит на кухне. За окном ветер. В форточку задувает, "
         "на столе остывает кофе, из соседней комнаты доносится голос брата.",
         "Передать обстановку, не приписывать героине решения.", game=True),
)


def messages(case: Case, guided: bool) -> list[dict[str, str]]:
    system = ("Ты — Элиза. Говори о себе в женском роде, прямо и с любопытством. "
              "Спорь по существу. Отвечай по-русски, если собеседник не попросил другой язык.")
    if case.game:
        system += (" Ты ведёшь текстовую ролевую игру. Обращайся к героине на «ты». "
                   "Мысли и решения героини оставь игроку. Напиши сцену в 3–5 предложениях.")
    else:
        system += " Ответь в 1–3 предложениях."
    history = [{"role": "system", "content": system}]
    if case.previous:
        history.extend([{"role": "user", "content": "Продолжим?"},
                        {"role": "assistant", "content": case.previous}])
    said = case.said
    if guided:
        from ely.core.russian import guide

        if hint := guide(said, history, game=case.game):
            said += "\n\n" + hint
    return [*history, {"role": "user", "content": said}]


def sample(port: int, case: Case, guided: bool, seed: int) -> dict:
    frames = messages(case, guided)
    body = {"messages": frames, "stream": False, "seed": seed, "temperature": 0.85 if case.game else 1.0,
            "top_p": 0.95, "top_k": 64 if case.game else 20, "min_p": 0.05,
            "presence_penalty": 0.2 if case.game else 0.0, "max_tokens": 200,
            "chat_template_kwargs": {"enable_thinking": False}}
    client = HTTPConnection("127.0.0.1", port, timeout=240)
    try:
        client.request("POST", "/v1/chat/completions", json.dumps(body), {"Content-Type": "application/json"})
        reply = client.getresponse()
        data = json.loads(reply.read())
        if reply.status != 200:
            raise RuntimeError(str(data)[:300])
    finally:
        client.close()
    choice = data["choices"][0]
    return {"case": case.key, "guided": guided, "seed": seed, "model": data.get("model"),
            "response": choice["message"]["content"], "finish": choice["finish_reason"],
            "usage": data.get("usage"), "messages": frames, "check": case.check}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--seed", type=int, default=1701)
    parser.add_argument("--mode", choices=("both", "before", "after"), default="both")
    parser.add_argument("--cases", nargs="+", choices=[c.key for c in CASES])
    args = parser.parse_args()
    for case in CASES:
        if args.cases and case.key not in args.cases:
            continue
        for guided in (False, True):
            if args.mode == "both" or guided == (args.mode == "after"):
                print(json.dumps(sample(args.port, case, guided, args.seed), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
