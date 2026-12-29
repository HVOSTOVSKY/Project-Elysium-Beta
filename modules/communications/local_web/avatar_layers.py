"""Share temporary layers and Euterpe beat timing between both renderers."""

import threading
import time

from ely.core.avatar import LAYERS, number, reaction


class Layers:
    _acts_lock: threading.Lock
    _act_seq: int

    def _layers_init(self):
        self._layers = {}
        self._beat = None

    def avatar_layers(self) -> dict:
        with self._acts_lock:
            now = time.time()
            active = {
                k: v.copy()
                for k, v in self._layers.items()
                if 0 <= now - v["at"] < v["duration"]
            }
            beat = self._beat
            transport = beat.copy() if beat and 0 <= now - beat["at"] < 1.5 else None
        return {"version": 1, "layers": active, "transport": transport}

    def avatar_transport(self, data: dict) -> dict:
        if not isinstance(data, dict):
            raise ValueError("Нужен снимок транспорта")
        beat = (
            None
            if data.get("stop") is True
            else {
                "beat": number(data.get("beat"), -256, 1e9),
                "bpm": number(data.get("bpm"), 1, 1000),
                "at": time.time(),
            }
        )
        with self._acts_lock:
            self._beat = beat
        return {"ok": True}

    def _receive_layer(self, ev) -> bool:
        layer = ev.get("layer")
        if not layer:
            return False
        try:
            item = reaction(
                layer,
                ev.get("name"),
                ev.get("duration", 5),
                ev.get("strength", 1),
                ev.get("x", 0),
                ev.get("y", 0),
            )
        except ValueError:
            return True
        with self._acts_lock:
            self._act_seq += 1
            self._layers[layer] = dict(item, id=self._act_seq, at=time.time())
        return True

    def _legacy_layer(self, key, at):
        if key in LAYERS["gesture"]:
            self._layers["gesture"] = dict(
                reaction("gesture", key, 6), id=self._act_seq, at=at
            )
