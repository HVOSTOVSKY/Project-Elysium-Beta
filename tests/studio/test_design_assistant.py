"""Check how Eliza proposes and reviews edits in Irida."""


from modules.studio.design.assistant import look, propose

CONTEXT = {"frame": {"w": 1920, "h": 1080, "name": "Слайд", "bg": "#ffffff"},
           "layers": [["n1", "text", "Заголовок", 120, 100, 900, 120, "#16121f", "Старый заголовок"],
                      ["n2", "rect", "Плашка", 0, 900, 1920, 180, "#7c5cff", ""]],
           "selected": ["n1"], "fonts": ["Onest", "Manrope", "Tenor Sans"]}


class Model:
    def __init__(self, ops, calls=None):
        self.ops, self.calls = ops, calls if calls is not None else []

    def chat_json(self, messages, schema, **kwargs):
        self.calls.append((messages, schema, kwargs))
        return {"summary": "Сделала обложку", "ops": self.ops}


def test_model_sees_frame_layers_and_returns_clean_ops():
    calls = []
    ops = [{"do": "set", "id": "n1", "text": "Элизиум", "size": 120, "fill": "#7C5CFF"},
           {"do": "add", "id": "new1", "kind": "ellipse", "x": 1500, "y": 200, "w": 300, "h": 300, "fill": "#ffd27a"},
           {"do": "add", "id": "new2", "kind": "text", "x": 120, "y": 260, "w": 900, "h": 60, "text": "Подзаголовок",
            "font": "Manrope", "size": 48}]
    got = propose(Model(ops, calls), {"prompt": "сделай обложку проекта", "context": CONTEXT})
    messages, schema, options = calls[0]
    assert "сделай обложку" in messages[1]["content"] and "Старый заголовок" in messages[1]["content"]
    assert "1920" in messages[1]["content"]
    assert schema["properties"]["ops"]["maxItems"] <= 40
    assert "Manrope" in schema["properties"]["ops"]["items"]["properties"]["font"]["enum"]
    assert 0 < options["max_tokens"] <= 3000
    assert got["summary"] == "Сделала обложку"
    assert [o["do"] for o in got["ops"]] == ["set", "add", "add"]
    assert got["ops"][0]["fill"] == "#7c5cff", "цвет — в нижнем регистре"


def test_bad_ops_are_dropped_not_executed():
    ops = [{"do": "set", "id": "n999", "fill": "#ffffff"},
           {"do": "set", "id": "n1", "fill": "красненький"},
           {"do": "delete", "id": "n2"},
           {"do": "add", "id": "n1", "kind": "rect", "x": 0, "y": 0, "w": 10, "h": 10},
           {"do": "add", "id": "new1", "kind": "rect", "x": 0, "y": 0, "w": 0, "h": 10}]
    got = propose(Model(ops), {"prompt": "почисти", "context": CONTEXT})
    assert [o["do"] for o in got["ops"]] == ["delete"]
    assert got["dropped"] == 4




def test_look_without_vision_reads_layers():
    class Text:
        def chat(self, messages, **kwargs):
            assert "Заголовок" in messages[-1]["content"]
            return type("R", (), {"content": "Заголовок мелковат."})()

    got = look(Text(), {"prompt": "", "context": CONTEXT, "image": ""}, vision=False)
    assert got["text"] == "Заголовок мелковат."
    assert got["saw"] is False
