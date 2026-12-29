"""Test research hypotheses with sandboxed prototypes and generate reports."""

from __future__ import annotations

import threading
import time
import uuid

from ely.kernel import Context, Manifest, Plugin, Risk, hook, tool

SIM_MAX_TIMEOUT = 300
SIM_CONCURRENCY = 2
SIM_KEEP = 20

MIN_HYP_CHARS = 15

class Sim:
    """Record the hypothesis, code, result and limitations of a single run."""

    def __init__(self, sid: str, hypothesis: str, code: str,
                 timeout: int, note: str):
        self.id = sid
        self.hypothesis = hypothesis
        self.code = code
        self.timeout = timeout
        self.note = note
        self.started = 0.0
        self.finished = 0.0
        self.result = ""
        self.error = ""
        self.reported = False

    def status(self) -> str:
        if self.error:
            return "failed"
        if self.finished:
            return "done"
        return "running"

    def as_line(self) -> str:
        mark = {"done": "готова", "failed": "сорвалась",
                "running": "считается"}[self.status()]
        return f"#{self.id} [{mark}] {self.hypothesis[:90]}"

class SimsPlugin(Plugin):
    manifest = Manifest(
        name="sims", version="0.1.0",
        provides=["service:sims", "hook:prompt.build", "tool:simulate",
                  "tool:sim_report"],
        description="Фоновые исследовательские симуляции в песочнице: "
                    "гипотеза → прототип → отчёт с ограничениями")

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.log = ctx.log
        self.app = None
        raw = getattr(ctx.cfg, "sims", None) or {}
        self.enabled = bool(raw.get("enabled", True))
        self.sims: dict[str, Sim] = {}
        self._lock = threading.Lock()
        self._running = 0

    def teardown(self) -> None:
        with self._lock:
            self.sims.clear()
            super().teardown()

    def health(self) -> tuple[bool, str]:
        if not self.enabled:
            return True, "выключен ([sims] enabled = false)"
        with self._lock:
            alive = sum(1 for s in self.sims.values() if not s.finished)
            fresh = sum(1 for s in self.sims.values()
                        if s.finished and not s.reported)
        return True, f"считается: {alive}, готово к отчёту: {fresh}"

    def _sandbox(self):

        if self.app is None:
            return None
        entry = getattr(getattr(self.app, "registry", None),
                        "plugins", {}).get("sandbox")
        return entry.instance if entry else None

    @tool("Test a hypothesis with self-contained code in a network-isolated background sandbox. "
          "Print the measurements. Fetch the result later with sim_report.",
          risk=Risk.SAFE)
    def simulate(self, hypothesis: str, code: str, timeout: int = 60,
                 note: str = "") -> str:
        """Start a background run and return its ID for sim_report."""
        if not self.enabled:
            return "симуляции выключены ([sims] enabled = false)"
        clean = " ".join(str(hypothesis or "").split())
        if len(clean) < MIN_HYP_CHARS or len(clean.split()) < 3:
            return ("гипотеза слишком куцая для проверки: сформулируй, что "
                    "именно проверяем и что сочтём ответом")
        if not str(code or "").strip():
            return "пустой код не проверяет ничего"
        limit = max(1, min(int(timeout or 60), SIM_MAX_TIMEOUT))
        with self._lock:
            if self._running >= SIM_CONCURRENCY:
                return (f"уже считает {self._running} прогонов (потолок "
                        f"{SIM_CONCURRENCY}): дождись отчётов, потом запускай")
            sid = uuid.uuid4().hex[:6]
            sim = Sim(sid, clean, str(code), limit, str(note or "")[:300])
            self.sims[sid] = sim

            while len(self.sims) > SIM_KEEP:
                self.sims.pop(next(iter(self.sims)))
            self._running += 1
        thread = threading.Thread(target=self._worker, args=(sim,),
                                  name=f"sim-{sid}", daemon=True)
        thread.start()
        return (f"симуляция #{sid} запущена в фоне: «{clean[:120]}». "
                f"Потолок {limit} с, клетка без сети. Отчёт появится в "
                f"следующем ходу; забрать — sim_report {sid}.")

    def _worker(self, sim: Sim) -> None:
        """Run the sandbox in a separate thread so the turn can continue."""
        try:
            sim.started = time.time()
            jail = self._sandbox()
            if jail is None:
                sim.error = "плагин sandbox не загружен — клетки нет"
                return
            sim.result = jail.sandbox_run(sim.code, lang="python",
                                          timeout=sim.timeout)
        except Exception as error:           # noqa: BLE001
            sim.error = str(error)[:400]
        finally:
            sim.finished = time.time()
            with self._lock:
                self._running = max(0, self._running - 1)
                ctx = self.ctx
                active = self.sims.get(sim.id) is sim
            if ctx is not None and active:
                ctx.bus.emit("sims.done", sim_id=sim.id,
                             ok=not sim.error, hypothesis=sim.hypothesis)
            self.log.info("симуляция #%s %s (%.1f с): %s", sim.id,
                          "готова" if not sim.error else "сорвалась",
                          sim.finished - sim.started,
                          (sim.error or sim.result or "")[:120])

    @tool("Retrieve the state, output and measurements of an earlier simulation by ID.", risk=Risk.SAFE)
    def sim_report(self, sim_id: str = "") -> str:
        if not self.enabled:
            return "симуляции выключены"
        with self._lock:
            if not self.sims:
                return "симуляций пока не было"
            if not sim_id:
                return "\n".join(["СИМУЛЯЦИИ:"] +
                                 [s.as_line() for s in self.sims.values()])
            sim = self.sims.get(str(sim_id).strip().lstrip("#"))
        if sim is None:
            return (f"симуляции #{sim_id} нет (в памяти последние "
                    f"{SIM_KEEP}; держи важные выводы в базе знаний)")
        sim.reported = True
        return self._format(sim)

    def _format(self, sim: Sim) -> str:
        took = (sim.finished or time.time()) - (sim.started or time.time())
        lines = [f"ОТЧЁТ ПО СИМУЛЯЦИИ #{sim.id}",
                 f"Гипотеза: {sim.hypothesis}"]
        if sim.note:
            lines.append(f"Замечание: {sim.note}")
        if not sim.finished:
            return "\n".join(lines + ["Статус: ещё считается — "
                                      "загляни отчётом позже"])
        if sim.error:
            return "\n".join(lines + [f"Статус: сорвалась — {sim.error}"])
        lines += [f"Статус: завершена за {took:.1f} с (потолок был "
                  f"{sim.timeout} с)", "", "Результат:", str(sim.result)]
        lines += ["", "ОГРАНИЧЕНИЯ ЭТОГО ОТПРАВЛЕНИЯ:",
                  "- один прогон: это иллюстрация, а не статистика; "
                  "для уверенности нужен разброс запусков",
                  "- клетка без сети и с потолком памяти/времени: модель "
                  "упрощения могла упереться в потолок, а не в природу",
                  "- код писал ты сама и его могла увести ошибка; "
                  "сверь расчёт с ожиданием до вывода"]
        return "\n".join(lines)

    @hook("prompt.build", priority=53)
    def tell_done(self, ev) -> None:

        if not self.enabled or ev.get("warm"):
            return
        with self._lock:
            fresh = [s for s in self.sims.values()
                     if s.finished and not s.reported][:1]
        if not fresh:
            return
        sim = fresh[0]
        sim.reported = True
        status = "готова" if not sim.error else "сорвалась"
        ev.data.setdefault("tail", []).append(
            f"## Фоновая симуляция\n"
            f"#{sim.id} {status}: «{sim.hypothesis[:100]}». "
            f"Отчёт — sim_report {sim.id}; если человек занят своим — "
            f"не перебивай, вернись к отчёту, когда он спросит или когда "
            f"будет к месту.")
