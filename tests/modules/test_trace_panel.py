"""A broken trace must not hide unrelated turns or skew the dashboard."""
import json
import sqlite3
import time
from types import SimpleNamespace as NS

import pytest

from modules.communications.local_web.plugin import LocalWebPlugin


@pytest.fixture
def panel():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("CREATE TABLE traces(id INTEGER PRIMARY KEY, at REAL, session TEXT, scope TEXT, payload TEXT)")
    web = LocalWebPlugin()
    web.app = NS(store=NS(db=db), registry=NS(services={"trace": True}, plugins={}))
    valid = dict(elapsed=7, input="hello", tools=["read"], steps=[{"gate": "denied"}],
                 model_calls=[dict(prompt_ms=500, predicted_ms=2000, predicted_n=40, cache_n=8, prompt_n=2)])
    db.execute("INSERT INTO traces VALUES(1, ?, 'one', 'default', ?)", (time.time(), json.dumps(valid)))
    try:
        yield web
    finally:
        db.close()


def damage(web, payload):
    web.app.store.db.execute("INSERT INTO traces VALUES(2, ?, 'two', 'default', ?)", (time.time(), payload))


@pytest.mark.parametrize("payload", ["{", "null", "[]", '{"steps":[false]}', '{"tools":7}', '{"elapsed":NaN}'])
def test_trace_list_skips_invalid_rows_and_detail_returns_an_error(panel, payload):
    damage(panel, payload)
    turns = panel.traces()["turns"]
    assert [row["id"] for row in turns] == [1]
    assert turns[0]["blocked"] == turns[0]["called"] == turns[0]["offered"] == 1
    assert panel.traces("1")["turn"]["payload"]["input"] == "hello"
    with pytest.raises(ValueError):
        panel.traces("2")
    assert panel.app.store.db.execute("SELECT count(*) FROM traces").fetchone()[0] == 2


@pytest.mark.parametrize("payload", [
    "{", "null", "[]", '{"elapsed":"N/A"}', '{"elapsed":Infinity}',
    '{"model_calls":[null]}', '{"model_calls":[{"prompt_n":12},{"predicted_ms":"bad"}]}',
    '{"model_calls":[{"cache_n":-8}]}', '{"model_calls":[{"prompt_ms":1e400}]}',
])
def test_pulse_excludes_invalid_timings_without_partial_sums(panel, payload):
    damage(panel, payload)
    result = panel.pulse()
    assert result["turns"] == 1
    assert result["median"] == 7
    assert result["cache"] == 0.8 and result["tps"] == 20
    assert len(result["recent"]) == 1
    json.dumps(result, allow_nan=False)
