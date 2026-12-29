"""Process one step of tool calls and guard against loops."""

from __future__ import annotations

import hashlib
import json
import logging

from . import language
from .work import active as active_work

REPEAT_LIMIT = 3
SAME_CALL_LIMIT = 2

log = logging.getLogger("ely.toolstep")


def run_calls(agent, reply, turn, nudge: bool) -> None:

    observed = False
    stop = False
    for tc in reply.tool_calls:
        work = getattr(agent, "work", None)
        turn.tool_calls += 1
        signature = f"{tc.name}:{json.dumps(tc.args, ensure_ascii=False, sort_keys=True)}"
        repeats = 0
        for previous in reversed(agent._recent):
            if previous != signature:
                break
            repeats += 1
        agent._recent.append(signature)
        agent._recent = agent._recent[-8:]
        executed_result = ""
        if tc.parse_error:
            if reply.finish == "length":
                result = (
                    "ОШИБКА: вызов инструмента оборвался из-за лимита "
                    "токенов, JSON-аргументы не разобрались и инструмент "
                    "НЕ запускался. Не склеивай оборванный JSON. Большой "
                    "файл пиши частями: первый вызов write_file с "
                    "mode=create, следующие — с mode=append.")
            else:
                result = (
                    "ОШИБКА: модель прислала неразбираемые JSON-аргументы; "
                    "инструмент НЕ запускался. Сформируй вызов заново.")
        elif repeats >= SAME_CALL_LIMIT:
            from .work import stop_loop
            stop_loop(agent, turn, f'Остановилась: повтор {tc.name} без продвижения. Поручение сохранено.')
            result = (f"ОСТАНОВЛЕНО: ты вызываешь {tc.name} с теми же "
                      f"аргументами {repeats + 1}-й раз подряд. Повтор "
                      f"ничего не изменит. Смени подход или скажи "
                      f"пользователю, что не получается, и почему.")
        elif not active_work(agent) and turn.tool_calls > agent.cfg.agent.max_tool_calls:
            result = (f"ОСТАНОВЛЕНО: на этот ход уже потрачено "
                      f"{turn.tool_calls} вызовов. Подведи итог тем, "
                      f"что есть, и объясни, что осталось неясным.")
        elif work is not None and work.must_change(tc.name, tc.args):
            result = (f"ОСТАНОВЛЕНО: {tc.name} с этими аргументами уже дважды "
                      "не сработал. Смени стратегию или честно объясни ограничение.")
        elif agent._tool_is_stuck(tc.name):
            result = (f"ОСТАНОВЛЕНО: {tc.name} уже несколько раз подряд "
                      "не дал результата. Не вызывай его снова в этом ходе; "
                      "спроси пользователя или честно объясни ограничение.")
        else:
            from .work import tool_progress
            with tool_progress(agent):
                executed_result = agent._run_tool(tc.name, tc.args)
            result = executed_result
            fingerprint = hashlib.sha1(result.encode("utf-8", "replace")).hexdigest()
            seen = agent._same_result.get(signature)
            if seen and seen[1] == fingerprint:
                repeats = agent._repeat_count.get(signature, 0) + 1
                agent._repeat_count[signature] = repeats
                log.info("повтор без изменений: %s (был на шаге %d, повтор %d)",
                         tc.name, seen[0], repeats)
                if repeats >= REPEAT_LIMIT:
                    from .work import stop_loop
                    stop_loop(agent, turn, f'Остановилась: {tc.name} возвращает тот же результат. Поручение сохранено.')
                    log.warning("%s повторён %d раз без изменений — обрываю ход",
                                tc.name, repeats)
                    result = (
                        f"СТОП. Вызов {tc.name} повторён {repeats} "
                        f"раз подряд с тем же результатом. Дальше "
                        f"так нельзя: ты в петле. Скажи человеку, "
                        f"что застряла, и на чём именно.")
                    stop = True
                result = (
                    f"ТО ЖЕ САМОЕ: этот вызов {tc.name} уже был на "
                    f"шаге {seen[0]}, и результат с тех пор НЕ "
                    f"изменился. Полный ответ смотри там. Если "
                    f"ждёшь другого — сначала что-то поменяй.")
            else:
                agent._repeat_count.pop(signature, None)
                agent._same_result[signature] = (turn.tool_calls, fingerprint)
        agent._tool_results.setdefault(tc.name, []).append(result)
        failure = None
        if work is not None and executed_result:
            failure = work.observe_tool(tc.name, tc.args, executed_result)
            observed = True
        if failure is not None and failure.requires_change:
            stop = True
        if nudge and tc is reply.tool_calls[-1]:
            result = f"{result}\n\n{language.NUDGE}"
        if work is not None and observed and (stop or tc is reply.tool_calls[-1]):


            if summary := work.prompt():
                result = f"{result}\n\n{summary}"
        agent._append({"role": "tool", "tool_call_id": tc.id,
                       "name": tc.name, "content": result})
        if stop:
            break
