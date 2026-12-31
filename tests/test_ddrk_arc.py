"""В журнале эксперимента должны остаться настоящие решатель и сетка."""


from modules.studio.imagegen import ddrk  # noqa: E402


def test_arc_short_report():
    for edm in (True, False):
        params = {"integrator": "arc", "scheduler": "ddrk_arc"}
        line = ddrk.describe("fast", "neutral", 6, edm, params)
        assert ", arc" in line and "ddrk_arc" in line
        assert "euler" not in line and "расписание модели" not in line


def test_ablation_rejects_fallback(monkeypatch):
    import pytest

    from modules.studio.imagegen.engine import Engine, Request

    engine = Engine("", "")
    req = Request("test", sampler_engine="ddrk", ddrk_extra={"integrator": "arc"})
    monkeypatch.setattr(ddrk, "sample", lambda *a, **kw: (None, "неизвестный arc"))
    with pytest.raises(RuntimeError, match="неизвестный arc"):
        engine._sample_ddrk(None, None, [], [], 6, 1., req)
    req.ddrk_extra = {}
    assert engine._sample_ddrk(None, None, [], [], 6, 1., req) is None


def test_ddrk_noise_prepared_only_by_unified(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from modules.studio.imagegen.engine import Engine, Request

    engine = Engine("", "")
    comfy = SimpleNamespace(prepare_noise=Mock(), sample=Mock())
    engine._comfy = (None, comfy, None, None)
    monkeypatch.setattr(engine, "_make_latent", lambda *a: ("latent", None, 1.))
    monkeypatch.setattr(engine, "_sample_ddrk", lambda *a, **kw: "arc output")
    req = Request("test", seed=7, sampler_engine="ddrk")
    assert engine._sample(None, [], [], req) == "arc output"
    comfy.prepare_noise.assert_not_called()
    monkeypatch.setattr(engine, "_sample_ddrk", lambda *a, **kw: None)
    engine._sample(None, [], [], req)
    comfy.prepare_noise.assert_called_once_with("latent", 7)
    assert comfy.sample.call_args.args[1] is comfy.prepare_noise.return_value
