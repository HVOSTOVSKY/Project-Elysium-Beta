
use std::sync::Arc;

use serde_json::Value;

use super::synth::Patch;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum FxKind {
    Eq,
    Filter,
    Drive,
    Chorus,
    Delay,
    Reverb,
    Comp,
    Gain,
    Limiter,
    Stereo,
    Clipper,
    Pump,
    Tune,
    DeEsser,
    VocalExpand,
    Master,
    Forge(u8),
    Vst3,
    Scope,
    Gross,
    Vocoder,
    Patcher,
    Transient,
    Carrier,
    Impulse,
}

pub struct ParamSpec {
    pub key: &'static str,
    pub label: &'static str,
    pub min: f32,
    pub max: f32,
    pub def: f32,
    pub unit: &'static str,
    pub log: bool,
}

const fn ps(
    key: &'static str,
    label: &'static str,
    min: f32,
    max: f32,
    def: f32,
    unit: &'static str,
) -> ParamSpec {
    ParamSpec {
        key,
        label,
        min,
        max,
        def,
        unit,
        log: false,
    }
}

const fn pl(
    key: &'static str,
    label: &'static str,
    min: f32,
    max: f32,
    def: f32,
    unit: &'static str,
) -> ParamSpec {
    ParamSpec {
        key,
        label,
        min,
        max,
        def,
        unit,
        log: true,
    }
}

pub const FX: [(FxKind, &str, &str); 37] = [
    (FxKind::Eq, "eq", "Эквалайзер"),
    (FxKind::Filter, "filter", "Фильтр"),
    (FxKind::Drive, "drive", "Перегруз"),
    (FxKind::Chorus, "chorus", "Хорус"),
    (FxKind::Delay, "delay", "Задержка"),
    (FxKind::Reverb, "reverb", "Реверб"),
    (FxKind::Comp, "comp", "Компрессор"),
    (
        FxKind::Gain,
        "gain",
        "Утилита (громкость, баланс, фаза, моно)",
    ),
    (FxKind::Limiter, "limiter", "Пиковый лимитер"),
    (FxKind::Stereo, "stereo", "Стерео M/S"),
    (FxKind::Clipper, "clipper", "Клиппер"),
    (
        FxKind::Pump,
        "pump",
        "Дакер (сайдчейн-кривая, как Kickstart)",
    ),
    (FxKind::Tune, "tune", "Строй"),
    (FxKind::DeEsser, "deesser", "Де-эссер"),
    (FxKind::VocalExpand, "vocal_expand", "Экспандер вокала"),
    (FxKind::Transient, "transient", "Транзиенты (3 полосы)"),
    (FxKind::Master, "master", "Мастер (как Ozone)"),
    (FxKind::Forge(0), "forge_ott", "OTT (многополосный)"),
    (FxKind::Forge(1), "forge_eq", "Параметрический EQ"),
    (FxKind::Forge(2), "forge_rv", "Ревер FDN"),
    (FxKind::Forge(3), "forge_dl", "Дилей с фильтрами"),
    (FxKind::Forge(4), "forge_ph", "Фазер"),
    (FxKind::Forge(5), "forge_fl", "Флэнджер"),
    (FxKind::Forge(6), "forge_hyp", "Hyper (суперсо)"),
    (FxKind::Forge(7), "forge_dim", "Dimension (ширина)"),
    (FxKind::Forge(8), "forge_fs", "Сдвиг частоты"),
    (FxKind::Forge(9), "forge_cv", "Свёртка (зал)"),
    (FxKind::Forge(10), "forge_dist", "Дисторшн «Гефеста»"),
    (FxKind::Forge(11), "forge_ut", "Утилита"),
    (
        FxKind::Forge(12),
        "forge_color",
        "Color · насыщение и атака",
    ),
    (FxKind::Vst3, "vst3", "VST3"),
    (
        FxKind::Scope,
        "analyzer",
        "Анализатор: спектр и волна (как SPAN)",
    ),
    (FxKind::Gross, "gross", "Грув-гейт (как Gross Beat)"),
    (
        FxKind::Vocoder,
        "vocoder",
        "Вокодер (голос со вставки-ключа)",
    ),
    (
        FxKind::Patcher,
        "patcher",
        "Патчер (ветки эффектов, как Patcher)",
    ),
    (
        FxKind::Carrier,
        "carrier",
        "Носитель (пластинка, кассета, сэмплер)",
    ),
    (
        FxKind::Impulse,
        "impulse",
        "Свой импульс (WAV кабинета или зала)",
    ),
];

pub const FORGE: [&str; 13] = [
    "ott", "eq", "rv", "dl", "ph", "fl", "hyp", "dim", "fs", "cv", "dist", "ut", "color",
];

fn ru(name: &str) -> &'static str {
    match name {
        "Rate" => "Скорость",
        "Detune" => "Расстройка",
        "Voices" => "Голоса",
        "Mix" => "Микс",
        "Attack" => "Атака",
        "Body" => "Тело",
        "Drive" => "Драйв",
        "Tilt" => "Наклон",
        "Tone" => "Тон",
        "Split Freq" => "Раздел полос",
        "Filter Freq" => "Фильтр",
        "Shift" => "Сдвиг",
        "Feedback" => "Отклик",
        "Size" => "Размер",
        "Depth" => "Глубина",
        "Freq" => "Частота",
        "Time" => "Время",
        "Ping-Pong" => "Пинг-понг",
        "Low Cut" => "Срез низа",
        "High Cut" => "Срез верха",
        "Up" => "Вверх",
        "Down" => "Вниз",
        "Low" => "Низ",
        "Mid" => "Середина",
        "High" => "Верх",
        "Output" => "Выход",
        "Low Freq" => "Частота низа",
        "Low Gain" => "Низ",
        "Mid Freq" => "Частота середины",
        "Mid Gain" => "Середина",
        "Mid Q" => "Добротность",
        "High Freq" => "Частота верха",
        "High Gain" => "Верх",
        "Decay" => "Хвост",
        "Damp" => "Глушение",
        "Pre-Delay" => "Предзадержка",
        "Width" => "Ширина",
        "Bass Mono" => "Моно низа",
        "Balance" => "Баланс",
        "Res" => "Резонанс",
        "Type" => "Тип",
        "Shape" => "Форма",
        "Filter" => "Фильтр",
        "Pre/Post" => "До / после",
        "IR" => "Помещение",
        other => Box::leak(other.to_string().into_boxed_str()),
    }
}

fn forge_params(i: u8) -> &'static [ParamSpec] {
    static S: std::sync::OnceLock<Vec<&'static [ParamSpec]>> = std::sync::OnceLock::new();
    let all = S.get_or_init(|| {
        let specs = super::forge::fx::specs();
        FORGE
            .iter()
            .map(|pre| {
                let head = format!("fx_{pre}_");
                let v: Vec<ParamSpec> = specs
                    .iter()
                    .filter(|p| p.key.starts_with(&head) && !p.key.ends_with("_on"))
                    .take(NP)
                    .map(|p| ParamSpec {
                        key: Box::leak(
                            p.key.trim_start_matches("fx_").to_string().into_boxed_str(),
                        ),
                        label: ru(&p.name),
                        min: p.min,
                        max: p.max,
                        def: if p.key == "fx_color_mix" { 0.7 } else { p.def },
                        unit: p.unit,
                        log: p.log,
                    })
                    .collect();
                &*Box::leak(v.into_boxed_slice())
            })
            .collect()
    });
    all.get(i as usize).copied().unwrap_or(&[])
}

pub fn fx_kind(name: &str) -> Option<FxKind> {
    FX.iter().find(|x| x.1 == name).map(|x| x.0)
}

pub fn fx_name(k: FxKind) -> (&'static str, &'static str) {
    FX.iter()
        .find(|x| x.0 == k)
        .map(|x| (x.1, x.2))
        .unwrap_or(("gain", "Усиление"))
}

pub fn fx_params(k: FxKind) -> &'static [ParamSpec] {
    const EQ: [ParamSpec; 25] = [
        ps("lo", "Полка низа", -18.0, 18.0, 0.0, "дБ"),
        ps("mid", "Середина", -18.0, 18.0, 0.0, "дБ"),
        ps("hi", "Полка верха", -18.0, 18.0, 0.0, "дБ"),
        pl("hp_f", "Срез низа", 20.0, 1000.0, 20.0, "Гц"),
        ps("hp_slope", "Крутизна среза (12/24)", 0.0, 1.0, 0.0, ""),
        pl("lo_f", "Частота полки низа", 30.0, 1000.0, 250.0, "Гц"),
        ps("p1_g", "Колокол 1", -18.0, 18.0, 0.0, "дБ"),
        pl("p1_f", "Частота 1", 30.0, 18000.0, 300.0, "Гц"),
        pl("p1_q", "Ширина 1", 0.2, 12.0, 1.0, "Q"),
        pl("mid_f", "Частота середины", 30.0, 18000.0, 1000.0, "Гц"),
        pl("mid_q", "Ширина середины", 0.2, 12.0, 0.5, "Q"),
        ps("p3_g", "Колокол 3", -18.0, 18.0, 0.0, "дБ"),
        pl("p3_f", "Частота 3", 30.0, 18000.0, 3500.0, "Гц"),
        pl("p3_q", "Ширина 3", 0.2, 12.0, 1.0, "Q"),
        pl("hi_f", "Частота полки верха", 1000.0, 16000.0, 4000.0, "Гц"),
        pl("lp_f", "Срез верха", 1000.0, 20000.0, 20000.0, "Гц"),
        ps("dyn1_thr", "Порог 1", -60.0, 0.0, -24.0, "дБ"),
        ps("dyn1_rng", "Динамика 1", -18.0, 18.0, 0.0, "дБ"),
        ps("dyn2_thr", "Порог середины", -60.0, 0.0, -24.0, "дБ"),
        ps("dyn2_rng", "Динамика середины", -18.0, 18.0, 0.0, "дБ"),
        ps("dyn3_thr", "Порог 3", -60.0, 0.0, -24.0, "дБ"),
        ps("dyn3_rng", "Динамика 3", -18.0, 18.0, 0.0, "дБ"),
        pl("dyn_att", "Атака динамики", 0.5, 100.0, 10.0, "мс"),
        pl("dyn_rel", "Отпускание динамики", 20.0, 1000.0, 150.0, "мс"),
        ps(
            "dyn_sc",
            "Ключ: вставка (0 — свой вход)",
            0.0,
            64.0,
            0.0,
            "",
        ),
    ];
    const FILTER: [ParamSpec; 8] = [
        ps("type", "Тип (НЧ / ВЧ / полоса / вырез)", 0.0, 3.0, 0.0, ""),
        pl("cutoff", "Срез", 20.0, 20000.0, 2000.0, "Гц"),
        ps("res", "Резонанс", 0.0, 0.95, 0.2, ""),
        ps("slope", "Крутизна (12 / 24 дБ)", 0.0, 1.0, 0.0, ""),
        ps("drive", "Драйв", 0.0, 1.0, 0.0, ""),
        ps("lfo_rate", "LFO: длина (0 — выкл.)", 0.0, 64.0, 0.0, "доли"),
        ps("lfo_depth", "LFO: глубина", 0.0, 4.0, 1.0, "окт"),
        ps("env", "Огибающая (автовау)", -4.0, 4.0, 0.0, "окт"),
    ];
    const DRIVE: [ParamSpec; 6] = [
        ps("amount", "Перегруз", 0.0, 1.0, 0.3, ""),
        ps("out", "Выход", -18.0, 6.0, -3.0, "дБ"),
        ps("type", "Тип (0 классика … 16 X-шейпер)", 0.0, 16.0, 0.0, ""),
        ps("tone", "Тон", -1.0, 1.0, 0.0, ""),
        pl("clean", "Чисто ниже (низ мимо)", 20.0, 1000.0, 20.0, "Гц"),
        ps("wet", "Мокрый", 0.0, 1.0, 1.0, ""),
    ];
    const CHORUS: [ParamSpec; 10] = [
        ps("depth", "Глубина", 0.0, 1.0, 0.5, ""),
        ps("rate", "Частота", 0.05, 5.0, 0.8, "Гц"),
        ps("voices", "Голоса", 1.0, 4.0, 1.0, ""),
        ps("delay", "Задержка", 2.0, 40.0, 15.0, "мс"),
        ps("width", "Ширина", 0.0, 1.0, 1.0, ""),
        ps("feedback", "Отклик", -0.9, 0.9, 0.0, ""),
        pl(
            "hi_cut",
            "Срез верха мокрого",
            1000.0,
            20000.0,
            20000.0,
            "Гц",
        ),
        pl("lo_cut", "Срез низа мокрого", 20.0, 1000.0, 20.0, "Гц"),
        ps("dry", "Сухой", 0.0, 1.0, 0.5, ""),
        ps("wet", "Мокрый", 0.0, 1.0, 0.7, ""),
    ];
    const DELAY: [ParamSpec; 6] = [
        ps("time", "Время", 0.0625, 2.0, 0.75, "доли"),
        ps("feedback", "Повторы", 0.0, 0.9, 0.38, ""),
        ps("pingpong", "Пинг-понг", 0.0, 1.0, 1.0, ""),
        ps("dry", "Сухой", 0.0, 1.0, 1.0, ""),
        pl("lo_cut", "Срез низа повторов", 20.0, 1000.0, 20.0, "Гц"),
        pl(
            "hi_cut",
            "Срез верха повторов",
            1000.0,
            20000.0,
            20000.0,
            "Гц",
        ),
    ];
    const REVERB: [ParamSpec; 5] = [
        ps("size", "Размер", 0.0, 1.0, 0.6, ""),
        ps("damp", "Глушение", 0.0, 1.0, 0.3, ""),
        ps("dry", "Сухой", 0.0, 1.0, 1.0, ""),
        ps("pre", "Предзадержка", 0.0, 200.0, 0.0, "мс"),
        pl("lo_cut", "Срез низа хвоста", 20.0, 1000.0, 20.0, "Гц"),
    ];
    const COMP: [ParamSpec; 10] = [
        ps("threshold", "Порог", -40.0, 0.0, -18.0, "дБ"),
        ps("ratio", "Степень", 1.0, 20.0, 4.0, ":1"),
        ps("attack", "Атака", 0.5, 100.0, 5.0, "мс"),
        ps("release", "Спад", 20.0, 1000.0, 150.0, "мс"),
        ps("makeup", "Подъём", 0.0, 18.0, 0.0, "дБ"),
        ps("key", "Ключ (вставка, 0 — свой)", 0.0, 32.0, 0.0, ""),
        ps("knee", "Мягкое колено", 0.0, 18.0, 0.0, "дБ"),
        ps("rms", "Детектор RMS (0 — пик)", 0.0, 1.0, 0.0, ""),
        pl("sc_hp", "Срез низа ключа", 20.0, 500.0, 20.0, "Гц"),
        ps("auto", "Автоподъём", 0.0, 1.0, 0.0, ""),
    ];
    const GAIN: [ParamSpec; 6] = [
        ps("db", "Усиление", -24.0, 24.0, 0.0, "дБ"),
        ps("pan", "Баланс", -1.0, 1.0, 0.0, ""),
        ps("inv_l", "Фаза L", 0.0, 1.0, 0.0, ""),
        ps("inv_r", "Фаза R", 0.0, 1.0, 0.0, ""),
        ps("mono", "Моно", 0.0, 1.0, 0.0, ""),
        ps("swap", "Обмен L/R", 0.0, 1.0, 0.0, ""),
    ];
    const LIMITER: [ParamSpec; 4] = [
        ps("ceiling", "Потолок (истинный пик)", -18.0, 0.0, -1.0, "дБ"),
        ps("input", "Вход", -12.0, 18.0, 0.0, "дБ"),
        pl("release", "Восстановление", 15.0, 500.0, 85.0, "мс"),
        ps("lookahead", "Упреждение", 0.5, 10.0, 1.5, "мс"),
    ];
    const STEREO: [ParamSpec; 4] = [
        ps("width", "Ширина", 0.0, 2.0, 1.0, "%"),
        ps("mid", "Середина", -18.0, 6.0, 0.0, "дБ"),
        ps("side", "Боковой", -18.0, 6.0, 0.0, "дБ"),
        ps("mono_bass", "Моно ниже", 0.0, 500.0, 100.0, "Гц"),
    ];
    const CLIPPER: [ParamSpec; 3] = [
        ps("ceiling", "Потолок", -18.0, 0.0, -1.0, "дБ"),
        ps("drive", "Вход", -12.0, 18.0, 2.0, "дБ"),
        ps("soft", "Мягкость", 0.0, 1.0, 0.24, "%"),
    ];
    const PUMP: [ParamSpec; 9] = [
        ps("rate", "Длина", 0.0625, 4.0, 1.0, "доли"),
        ps("depth", "Глубина", 0.0, 1.0, 0.85, ""),
        ps("shape", "Возврат (доля длины)", 0.05, 1.0, 0.35, ""),
        ps("key", "Ключ (вставка, 0 — по темпу)", 0.0, 32.0, 0.0, ""),
        ps(
            "curve",
            "Кривая (0 классика … 6 дыхание)",
            0.0,
            6.0,
            0.0,
            "",
        ),
        ps("attack", "Атака", 0.0, 20.0, 1.5, "мс"),
        ps("offset", "Сдвиг фазы", 0.0, 0.5, 0.0, ""),
        ps("threshold", "Порог ключа", -48.0, 0.0, -24.0, "дБ"),
        ps(
            "band",
            "Только низ ниже (0 — вся полоса)",
            0.0,
            500.0,
            0.0,
            "Гц",
        ),
    ];
    const PATCHER: [ParamSpec; 6] = [
        ps("a", "Ветка A", -60.0, 12.0, 0.0, "дБ"),
        ps("b", "Ветка B", -60.0, 12.0, -60.0, "дБ"),
        ps("c", "Ветка C", -60.0, 12.0, -60.0, "дБ"),
        ps("split", "Полосы (0 — параллельно)", 0.0, 1.0, 0.0, ""),
        ps("f1", "Низ / середина", 40.0, 1000.0, 200.0, "Гц"),
        ps("f2", "Середина / верх", 1000.0, 12000.0, 3000.0, "Гц"),
    ];
    const VOCODER: [ParamSpec; 4] = [
        ps("key", "Голос (вставка-ключ)", 0.0, 32.0, 0.0, ""),
        ps("release", "Спад", 5.0, 300.0, 60.0, "мс"),
        ps("bright", "Яркость", 0.0, 1.0, 0.4, ""),
        ps("out", "Выход", -12.0, 12.0, 0.0, "дБ"),
    ];
    const GROSS: [ParamSpec; 3] = [
        ps("preset", "Шаблон", 0.0, 7.0, 0.0, ""),
        ps("depth", "Глубина", 0.0, 1.0, 1.0, ""),
        ps("smooth", "Сглаживание", 0.5, 30.0, 3.0, "мс"),
    ];
    const MASTER: [ParamSpec; 9] = [
        ps("density", "Плотность", 0.0, 1.0, 0.4, ""),
        ps("low", "Низ", -6.0, 6.0, 0.0, "дБ"),
        ps("high", "Верх", -6.0, 6.0, 0.0, "дБ"),
        ps("width", "Ширина верха", 0.0, 2.0, 1.1, "%"),
        ps("ceiling", "Потолок", -3.0, 0.0, -1.0, "дБ"),
        ps("loud", "Громкость", 0.0, 12.0, 4.0, "дБ"),
        pl("x_low", "Раздел низа", 40.0, 500.0, 120.0, "Гц"),
        pl("x_high", "Раздел верха", 1000.0, 12000.0, 4000.0, "Гц"),
        ps("target", "Цель LUFS (0 — выкл.)", -24.0, 0.0, 0.0, "LUFS"),
    ];
    const TUNE: [ParamSpec; 7] = [
        ps("amount", "Сила", 0.0, 1.0, 0.65, ""),
        ps("speed", "Скорость", 0.0, 1.0, 0.35, ""),
        ps("scale", "По ладу", 0.0, 1.0, 1.0, ""),
        ps("tonic", "Тоника (C…B, 12 — из пьесы)", 0.0, 12.0, 12.0, ""),
        ps("mode", "Лад (0 — из пьесы)", 0.0, 4.0, 0.0, ""),
        ps("formant", "Форманты", 0.0, 1.0, 1.0, ""),
        ps("humanize", "Живость", 0.0, 1.0, 0.6, ""),
    ];
    const DEESSER: [ParamSpec; 4] = [
        pl("frequency", "Частота", 3200.0, 11000.0, 6500.0, "Гц"),
        ps("threshold", "Порог", -50.0, -8.0, -25.0, "дБ"),
        ps("amount", "Макс. ослабление", 0.0, 14.0, 6.0, "дБ"),
        pl("release", "Восстановление", 20.0, 250.0, 85.0, "мс"),
    ];
    const SCOPE: [ParamSpec; 6] = [
        ps(
            "compare",
            "Сравнить со вставкой (0 — нет)",
            0.0,
            64.0,
            0.0,
            "",
        ),
        ps("slope", "Наклон", 0.0, 6.0, 4.5, "дБ/окт"),
        ps("speed", "Плавность", 0.0, 0.97, 0.7, ""),
        ps("smooth", "Сглаживание по частоте", 0.0, 1.0, 0.3, ""),
        ps("hold", "Удержание пиков", 0.0, 1.0, 1.0, ""),
        ps("view", "Вид (0 всё, 1 спектр, 2 волна)", 0.0, 2.0, 0.0, ""),
    ];
    const TRANSIENT: [ParamSpec; 9] = [
        pl("f1", "Раздел низ/середина", 60.0, 1000.0, 200.0, "Гц"),
        pl("f2", "Раздел середина/верх", 1000.0, 12000.0, 3000.0, "Гц"),
        ps("lo_att", "Удар низа", -1.0, 1.0, 0.0, ""),
        ps("lo_sus", "Хвост низа", -1.0, 1.0, 0.0, ""),
        ps("mid_att", "Удар середины", -1.0, 1.0, 0.0, ""),
        ps("mid_sus", "Хвост середины", -1.0, 1.0, 0.0, ""),
        ps("hi_att", "Удар верха", -1.0, 1.0, 0.0, ""),
        ps("hi_sus", "Хвост верха", -1.0, 1.0, 0.0, ""),
        ps("out", "Выход", -12.0, 12.0, 0.0, "дБ"),
    ];
    const CARRIER: [ParamSpec; 5] = [
        ps("medium", "Носитель", 0.0, 2.0, 0.0, ""),
        ps("wear", "Износ", 0.0, 1.0, 0.35, ""),
        ps("motion", "Плавание", 0.0, 1.0, 0.3, ""),
        ps("noise", "Шум и щелчки", 0.0, 1.0, 0.25, ""),
        ps("protect", "Защита низа", 0.0, 300.0, 120.0, "Гц"),
    ];
    const EXPAND: [ParamSpec; 3] = [
        ps("threshold", "Порог", -65.0, -16.0, -40.0, "дБ"),
        ps("range", "Макс. ослабление", 0.0, 24.0, 12.0, "дБ"),
        pl("release", "Закрытие", 35.0, 500.0, 145.0, "мс"),
    ];
    match k {
        FxKind::Eq => &EQ,
        FxKind::Filter => &FILTER,
        FxKind::Drive => &DRIVE,
        FxKind::Chorus => &CHORUS,
        FxKind::Delay => &DELAY,
        FxKind::Reverb => &REVERB,
        FxKind::Comp => &COMP,
        FxKind::Gain => &GAIN,
        FxKind::Limiter => &LIMITER,
        FxKind::Stereo => &STEREO,
        FxKind::Clipper => &CLIPPER,
        FxKind::Pump => &PUMP,
        FxKind::Tune => &TUNE,
        FxKind::DeEsser => &DEESSER,
        FxKind::VocalExpand => &EXPAND,
        FxKind::Transient => &TRANSIENT,
        FxKind::Carrier => &CARRIER,
        FxKind::Impulse => &[],
        FxKind::Master => &MASTER,
        FxKind::Forge(i) => forge_params(i),
        FxKind::Vst3 => &[],
        FxKind::Scope => &SCOPE,
        FxKind::Gross => &GROSS,
        FxKind::Vocoder => &VOCODER,
        FxKind::Patcher => &PATCHER,
    }
}

pub fn fx_group(kind: FxKind) -> &'static str {
    match kind {
        FxKind::Eq
        | FxKind::Comp
        | FxKind::Gain
        | FxKind::Limiter
        | FxKind::Stereo
        | FxKind::Clipper
        | FxKind::Master => "Мастеринг и динамика",
        FxKind::Chorus | FxKind::Delay | FxKind::Reverb => "Пространство",
        FxKind::Filter | FxKind::Drive | FxKind::Tune => "Тембр",
        FxKind::Pump => "Мастеринг и динамика",
        FxKind::VocalExpand | FxKind::DeEsser => "Вокал",
        FxKind::Forge(0) | FxKind::Forge(1) => "Мастеринг и динамика",
        FxKind::Forge(2) | FxKind::Forge(3) | FxKind::Forge(7) | FxKind::Forge(9) => "Пространство",
        FxKind::Forge(4) | FxKind::Forge(5) | FxKind::Forge(6) | FxKind::Forge(8) => "Модуляция",
        FxKind::Forge(_) => "Тембр",
        FxKind::Vst3 => "VST3",
        FxKind::Scope => "Мастеринг и динамика",
        FxKind::Gross => "Модуляция",
        FxKind::Vocoder => "Вокал",
        FxKind::Patcher => "Маршрут",
        FxKind::Transient => "Мастеринг и динамика",
        FxKind::Carrier => "Тембр",
        FxKind::Impulse => "Пространство",
    }
}

pub fn fx_presets(kind: FxKind) -> &'static [super::fx_presets::Preset] {
    super::fx_presets::presets(kind)
}

#[derive(Clone, Debug, PartialEq)]
pub struct VstSlot {
    pub path: String,
    pub state: (Vec<u8>, Vec<u8>),
    pub params: Vec<(u32, f64)>,
}

pub const NP: usize = 32;

#[derive(Clone, Debug, PartialEq)]
pub struct FxDef {
    pub kind: FxKind,
    pub vst: Option<std::sync::Arc<VstSlot>>,
    pub missing_vst: Option<String>,
    pub on: bool,
    pub mix: f32,
    pub p: [f32; NP],
    pub branches: Vec<Vec<FxDef>>,
    pub ir: Option<std::sync::Arc<super::impulse::Impulse>>,
}

impl FxDef {
    pub fn from_json(v: &Value) -> Option<FxDef> {
        let kind = fx_kind(v["type"].as_str()?)?;
        let mut p = [0.0f32; NP];
        for (i, s) in fx_params(kind).iter().enumerate() {
            p[i] = v["p"][s.key]
                .as_f64()
                .map(|x| x as f32)
                .unwrap_or(s.def)
                .clamp(s.min, s.max);
        }
        let vst = (kind == FxKind::Vst3)
            .then(|| {
                super::browser::vst_path(&txt(&v["plugin"])).map(|path| {
                    std::sync::Arc::new(VstSlot {
                        path: path.to_string_lossy().to_string(),
                        state: vst_state(v),
                        params: vst_params(v),
                    })
                })
            })
            .flatten();
        let branches = if kind == FxKind::Patcher {
            (0..3)
                .map(|b| {
                    v["branches"][b]
                        .as_array()
                        .into_iter()
                        .flatten()
                        .filter_map(FxDef::from_json)
                        .filter(|d| !matches!(d.kind, FxKind::Patcher | FxKind::Vst3))
                        .collect()
                })
                .collect()
        } else {
            Vec::new()
        };
        let ir = (kind == FxKind::Impulse)
            .then(|| super::impulse::cached(&txt(&v["ir"])))
            .flatten();
        let missing_vst = (kind == FxKind::Vst3 && vst.is_none()).then(|| txt(&v["plugin"]));
        Some(FxDef {
            kind,
            vst,
            missing_vst,
            on: v["on"].as_bool() != Some(false),
            mix: v["mix"].as_f64().unwrap_or(1.0).clamp(0.0, 1.0) as f32,
            p,
            branches,
            ir,
        })
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct InsertDef {
    pub vol: f32,
    pub pan: f32,
    pub mute: bool,
    pub solo: bool,
    pub fx: Vec<FxDef>,
    pub sends: Vec<(usize, f32)>,
    pub pre: Vec<usize>,
    pub to_master: bool,
}

impl Default for InsertDef {
    fn default() -> Self {
        InsertDef {
            vol: 0.8,
            pan: 0.0,
            mute: false,
            solo: false,
            fx: Vec::new(),
            sends: Vec::new(),
            pre: Vec::new(),
            to_master: true,
        }
    }
}

impl InsertDef {
    pub fn with_key(mut self, key: &str) -> InsertDef {
        let (tonic, kind) = super::harmony::key_parts(key);
        for fx in self.fx.iter_mut().filter(|f| f.kind == FxKind::Tune) {
            fx.p[super::fx::TUNE_TONIC] = tonic as f32;
            fx.p[super::fx::TUNE_KIND] = kind as f32;
        }
        self
    }

    pub fn from_json(v: &Value, solo: bool) -> InsertDef {
        InsertDef {
            vol: v["vol"].as_f64().unwrap_or(0.8).clamp(0.0, 1.25) as f32,
            pan: v["pan"].as_f64().unwrap_or(0.0).clamp(-1.0, 1.0) as f32,
            mute: v["mute"].as_bool() == Some(true),
            solo,
            fx: {
                let mut fx: Vec<FxDef> = v["fx"]
                    .as_array()
                    .map(|a| a.iter().filter_map(FxDef::from_json).collect())
                    .unwrap_or_default();
                super::fx_rack::apply(&mut fx, v);
                fx
            },
            sends: v["sends"]
                .as_array()
                .map(|a| {
                    a.iter()
                        .filter_map(|s| {
                            Some((
                                s["to"].as_u64()? as usize,
                                s["level"].as_f64().unwrap_or(1.0).clamp(0.0, 1.0) as f32,
                            ))
                        })
                        .collect()
                })
                .unwrap_or_default(),
            pre: v["sends"]
                .as_array()
                .map(|a| {
                    a.iter()
                        .filter(|s| s["pre"].as_bool() == Some(true))
                        .filter_map(|s| s["to"].as_u64().map(|x| x as usize))
                        .collect()
                })
                .unwrap_or_default(),
            to_master: v["master"].as_bool() != Some(false),
        }
    }
}

pub struct Sample {
    pub sr: u32,
    pub l: Vec<f32>,
    pub r: Vec<f32>,
    pub peak: f32,
}

#[derive(Clone, Debug, PartialEq)]
pub struct SamplerOpts {
    pub root: u8,
    pub start: f32,
    pub end: f32,
    pub reverse: bool,
    pub normalize: bool,
    pub a: f32,
    pub d: f32,
    pub s: f32,
    pub r: f32,
    pub fixed: bool,
    pub slices: Vec<f32>,
    pub oneshot: bool,
    pub chokes: Vec<u8>,
}

#[derive(Clone)]
pub enum Gen {
    Gm {
        program: i32,
        drums: bool,
    },
    Sampler(Arc<Sample>, SamplerOpts),
    Synth(Arc<Patch>),
    Faust(String, Vec<(String, f32)>),
    Vst3(String, Arc<(Vec<u8>, Vec<u8>)>, Vec<(u32, f64)>),
    MissingVst(String),
    MissingSample(String),
    Silent,
}

impl Gen {
    pub fn sig(&self) -> String {
        match self {
            Gen::Gm { program, drums } => format!("gm:{program}:{drums}"),
            Gen::Sampler(s, o) => format!("smp:{:p}:{o:?}", Arc::as_ptr(s)),
            Gen::Synth(p) => format!("syn:{}", p.sig),
            Gen::Faust(id, params) if id == "sirin" => super::forge::patch::linked::id(params)
                .map_or_else(|| format!("voice:{id}"), |key| format!("voice:{id}:{key}")),
            Gen::Faust(id, _) if super::voice::owns(id) => format!("voice:{id}"),
            Gen::Faust(id, _) => format!("faust:{id}"),
            Gen::Vst3(path, st, _) => {
                let h =
                    st.0.iter()
                        .chain(&st.1)
                        .fold(0xcbf2_9ce4_8422_2325u64, |h, &b| {
                            (h ^ b as u64).wrapping_mul(0x100_0000_01b3)
                        });
                format!("vst3:{path}:{h:x}")
            }
            Gen::MissingVst(name) => format!("missing-vst:{name}"),
            Gen::MissingSample(name) => format!("missing-sample:{name}"),
            Gen::Silent => "silent".into(),
        }
    }
}

#[derive(Clone)]
pub struct ChanDef {
    pub generator: Gen,
    pub vol: f32,
    pub pan: f32,
    pub mute: bool,
    pub solo: bool,
    pub insert: usize,
    pub cut: u8,
    pub cut_by: u8,
}

pub type NoteEv = (f64, f64, u8, u8);

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct NoteX {
    pub pan: f32,
    pub fine: f32,
    pub cut: f32,
    pub res: f32,
    pub slide: bool,
}

impl Default for NoteX {
    fn default() -> Self {
        NoteX {
            pan: 0.0,
            fine: 0.0,
            cut: 0.5,
            res: 0.5,
            slide: false,
        }
    }
}

impl NoteX {
    pub fn of(n: &Value) -> NoteX {
        let f = |k: &str, d: f64, lo: f64, hi: f64| n[k].as_f64().unwrap_or(d).clamp(lo, hi) as f32;
        NoteX {
            pan: f("pan", 0.0, -1.0, 1.0),
            fine: f("fine", 0.0, -100.0, 100.0),
            cut: f("cut", 0.5, 0.0, 1.0),
            res: f("res", 0.5, 0.0, 1.0),
            slide: n["slide"].as_bool() == Some(true),
        }
    }

    pub fn neutral(&self) -> bool {
        *self == NoteX::default()
    }
}

#[derive(Clone)]
pub struct AudioDef {
    pub sample: Arc<Sample>,
    pub start: f64,
    pub offset: f64,
    pub len: f64,
    pub gain: f32,
    pub fade_in: f64,
    pub fade_out: f64,
    pub pan: f32,
    pub insert: usize,
    pub pitch: f32,
    pub speed: f32,
    pub loop_on: bool,
    pub loop_a: f32,
    pub loop_b: f32,
    pub warps: Vec<f32>,
    pub tonal: bool,
}

#[derive(Clone, Debug, PartialEq)]
pub enum Target {
    ChanVol(usize),
    ChanPan(usize),
    InsVol(usize),
    InsPan(usize),
    FxMix(usize, usize),
    FxParam(usize, usize, usize),
    DeviceParam(usize, String, String),
    Tempo,
}

pub const TEMPO_LO: f64 = 40.0;
pub const TEMPO_HI: f64 = 240.0;

pub fn tempo_of(v: f32) -> f64 {
    TEMPO_LO + v.clamp(0.0, 1.0) as f64 * (TEMPO_HI - TEMPO_LO)
}

pub fn tempo_norm(bpm: f64) -> f32 {
    ((bpm - TEMPO_LO) / (TEMPO_HI - TEMPO_LO)).clamp(0.0, 1.0) as f32
}

impl Target {
    pub fn parse(s: &str) -> Option<Target> {
        let p: Vec<&str> = s.split(':').collect();
        let n = |i: usize| p.get(i).and_then(|x| x.parse::<usize>().ok());
        if s == "tempo" {
            return Some(Target::Tempo);
        }
        match (p.first().copied(), p.get(2).copied()) {
            (Some("ch"), Some("vol")) => Some(Target::ChanVol(n(1)?)),
            (Some("ch"), Some("pan")) => Some(Target::ChanPan(n(1)?)),
            (Some("ely"), Some(id)) if p.len() == 4 && super::voice::is_native(id) => {
                Some(Target::DeviceParam(n(1)?, id.to_owned(), p[3].to_owned()))
            }
            (Some("ins"), Some("vol")) => Some(Target::InsVol(n(1)?)),
            (Some("ins"), Some("pan")) => Some(Target::InsPan(n(1)?)),
            (Some("ins"), Some("fx")) if p.get(4) == Some(&"mix") => {
                Some(Target::FxMix(n(1)?, n(3)?))
            }
            (Some("ins"), Some("fx")) if p.get(4) == Some(&"p") => {
                Some(Target::FxParam(n(1)?, n(3)?, n(5)?))
            }
            _ => None,
        }
    }

    pub fn label(&self) -> String {
        match *self {
            Target::Tempo => "Темп".into(),
            Target::ChanVol(i) => format!("канал {} · громкость", i + 1),
            Target::ChanPan(i) => format!("канал {} · панорама", i + 1),
            Target::InsVol(i) => format!("{} · фейдер", ins_label(i)),
            Target::InsPan(i) => format!("{} · панорама", ins_label(i)),
            Target::FxMix(i, s) => format!("{} · слот {} · mix", ins_label(i), s + 1),
            Target::FxParam(i, s, k) => {
                format!("{} · слот {} · ручка {}", ins_label(i), s + 1, k + 1)
            }
            Target::DeviceParam(i, ref id, ref key) => {
                let specs = super::voice::specs(id);
                let name = specs
                    .iter()
                    .chain(super::voice::effect_specs())
                    .find(|s| s.key == *key)
                    .map(|s| s.name.as_str())
                    .unwrap_or(key);
                format!("{} · {} · {name}", i + 1, super::voice::title(id))
            }
        }
    }
}

pub fn ins_label(i: usize) -> String {
    if i == 0 {
        "Мастер".into()
    } else {
        format!("Вставка {i}")
    }
}

#[derive(Clone)]
pub struct AutoDef {
    pub target: Target,
    pub start: f64,
    pub len: f64,
    pub offset: f64,
    pub points: Vec<(f64, f32)>,
}

pub fn automation_points(clip: &Value) -> Vec<(f64, f32)> {
    let mut points: Vec<_> = clip["auto"]["points"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|p| {
            Some((
                p.get(0)?.as_f64()?,
                p.get(1)?.as_f64()?.clamp(0.0, 1.0) as f32,
            ))
        })
        .collect();
    points.sort_by(|a, b| a.0.total_cmp(&b.0));
    points
}

pub fn automation_value(points: &[(f64, f32)], t: f64) -> Option<f32> {
    let first = points.first()?;
    let i = points.partition_point(|p| p.0 <= t);
    Some(match i {
        0 => first.1,
        i if i >= points.len() => points[points.len() - 1].1,
        i => {
            let (a, b) = (points[i - 1], points[i]);
            let u = ((t - a.0) / (b.0 - a.0).max(1e-9)) as f32;
            a.1 + (b.1 - a.1) * u
        }
    })
}

impl AutoDef {
    pub fn at(&self, beat: f64) -> Option<f32> {
        let t = beat - self.start;
        if !(0.0..self.len).contains(&t) {
            return None;
        }
        automation_value(&self.points, self.offset + t)
    }
}

impl Project {
    #[cfg(test)]
    pub fn note_x(&self, ch: usize, k: usize) -> NoteX {
        match (self.props.get(ch), self.notes.get(ch)) {
            (Some(x), Some(n)) if x.len() == n.len() => x.get(k).copied().unwrap_or_default(),
            _ => NoteX::default(),
        }
    }

    pub fn tempo_at(&self, beat: f64) -> f64 {
        let mut best: Option<&AutoDef> = None;
        for a in self
            .autos
            .iter()
            .filter(|a| a.target == Target::Tempo && a.start <= beat)
        {
            if best.is_none_or(|b| a.start >= b.start) {
                best = Some(a);
            }
        }
        match best {
            None => self.tempo,
            Some(a) => {
                let t = (beat - a.start).min(a.len - 1e-9).max(0.0);
                automation_value(&a.points, a.offset + t)
                    .map(|v| {
                        if (0.0..=1.0).contains(&v) {
                            tempo_of(v)
                        } else {
                            TEMPO_LO + v as f64 * (TEMPO_HI - TEMPO_LO)
                        }
                    })
                    .unwrap_or(self.tempo)
            }
        }
        .max(20.0)
    }

    pub fn has_tempo_map(&self) -> bool {
        self.autos.iter().any(|a| a.target == Target::Tempo)
    }

    pub fn seconds_at(&self, beat: f64) -> f64 {
        if !self.has_tempo_map() {
            return beat * 60.0 / self.tempo.max(20.0);
        }
        const STEP: f64 = 1.0 / 32.0;
        let mut t = 0.0;
        let mut b = 0.0;
        while b < beat {
            let d = STEP.min(beat - b);
            t += d * 60.0 / self.tempo_at(b + d * 0.5);
            b += d;
        }
        t
    }
}

#[derive(Clone)]
pub struct Project {
    pub tempo: f64,
    pub meters: Vec<(f64, (u8, u8))>,
    pub meter: (u8, u8),
    pub length: f64,
    pub chans: Vec<ChanDef>,
    pub notes: Vec<Vec<NoteEv>>,
    pub props: Vec<Vec<NoteX>>,
    pub inserts: Vec<InsertDef>,
    pub audio: Vec<AudioDef>,
    pub autos: Vec<AutoDef>,
    pub bars: Vec<f64>,
}

#[derive(Clone, Debug, PartialEq)]
pub enum Mode {
    Song,
    Pattern(i64),
}

pub fn txt(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        Value::Null => String::new(),
        other => other.to_string(),
    }
}

fn tempo_marker_autos(p: &Value, length: f64) -> Vec<AutoDef> {
    let mut marks: Vec<(f64, f64)> = p["playlist"]["markers"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|m| Some((m["beat"].as_f64()?.max(0.0), m["tempo"].as_f64()?)))
        .collect();
    marks.sort_by(|a, b| a.0.total_cmp(&b.0));
    marks
        .iter()
        .enumerate()
        .filter_map(|(i, &(start, bpm))| {
            let end = marks.get(i + 1).map_or(length, |next| next.0);
            let len = end - start;
            if len <= 1e-9 {
                return None;
            }
            let value = ((bpm.clamp(20., 400.) - TEMPO_LO) / (TEMPO_HI - TEMPO_LO)) as f32;
            Some(AutoDef {
                target: Target::Tempo,
                start,
                len,
                offset: 0.0,
                points: vec![(0.0, value), (len, value)],
            })
        })
        .collect()
}

pub fn meter_of(p: &Value) -> (u8, u8) {
    let m = p["meter"].as_array().cloned().unwrap_or_default();
    let num = m
        .first()
        .and_then(|x| x.as_u64())
        .unwrap_or(4)
        .clamp(1, 255) as u8;
    let raw_den = m.get(1).and_then(|x| x.as_u64()).unwrap_or(4);
    let den = if raw_den.is_power_of_two() {
        raw_den.clamp(1, 32) as u8
    } else {
        4
    };
    (num, den)
}

pub fn beats_per_bar(p: &Value) -> f64 {
    let m = p["meter"].as_array().cloned().unwrap_or_default();
    let num = m.first().and_then(|x| x.as_f64()).unwrap_or(4.0);
    let den = m.get(1).and_then(|x| x.as_f64()).unwrap_or(4.0);
    num * 4.0 / den
}

pub fn meter_beats(num: f64, den: f64) -> f64 {
    num.max(1.0) * 4.0 / den.max(1.0)
}

pub fn meter_map(p: &Value) -> Vec<(f64, f64)> {
    let mut v = vec![(0.0, beats_per_bar(p))];
    let mut marks: Vec<(f64, f64)> = p["playlist"]["markers"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|m| {
            let mt = m["meter"].as_array()?;
            let (n, d) = (mt.first()?.as_f64()?, mt.get(1)?.as_f64()?);
            Some((m["beat"].as_f64()?.max(0.0), meter_beats(n, d)))
        })
        .collect();
    marks.sort_by(|a, b| a.0.total_cmp(&b.0));
    for (at, bpb) in marks {
        if at <= 1e-9 {
            v[0].1 = bpb;
        } else {
            v.push((at, bpb));
        }
    }
    v
}

pub fn bar_lines(p: &Value, until: f64) -> Vec<f64> {
    let map = meter_map(p);
    let mut out = Vec::new();
    let mut b = 0.0;
    let mut k = 0;
    while b < until && out.len() < 4096 {
        while k + 1 < map.len() && map[k + 1].0 <= b + 1e-9 {
            k += 1;
        }
        out.push(b);
        let next = b + map[k].1;
        b = match map.get(k + 1) {
            Some((at, _)) if *at < next - 1e-9 => *at,
            _ => next,
        };
    }
    out
}

pub fn pattern(p: &Value, id: i64) -> Option<&Value> {
    p["patterns"]
        .as_array()?
        .iter()
        .find(|x| x["id"].as_i64() == Some(id))
}

fn note_tuple(n: &Value) -> NoteEv {
    (
        n["start"].as_f64().unwrap_or(0.0),
        n["dur"].as_f64().unwrap_or(0.25),
        n["pitch"].as_u64().unwrap_or(60).min(127) as u8,
        n["vel"].as_f64().unwrap_or(90.0).clamp(1.0, 127.0) as u8,
    )
}

pub fn pattern_len(p: &Value, id: i64) -> f64 {
    let bpb = beats_per_bar(p);
    let Some(pt) = pattern(p, id) else { return bpb };
    let own = pt["beats"].as_f64().unwrap_or(0.0);
    let end = pt["notes"]
        .as_array()
        .map(|ns| {
            ns.iter()
                .map(|n| n["start"].as_f64().unwrap_or(0.0) + n["dur"].as_f64().unwrap_or(0.0))
                .fold(0.0f64, f64::max)
        })
        .unwrap_or(0.0);
    own.max((end / bpb - 1e-9).ceil() * bpb).max(bpb)
}

pub fn clip_beats(p: &Value, c: &Value) -> f64 {
    let bpb = beats_per_bar(p);
    if let Some(b) = c["beats"].as_f64().filter(|b| *b > 0.0) {
        return b;
    }
    if c.get("pattern").is_some() {
        return pattern_len(p, c["pattern"].as_i64().unwrap_or(-1));
    }
    if let Some(path) = c["path"].as_str().filter(|s| !s.is_empty()) {
        use super::file_cache::Previews;
        thread_local! {
            static LENGTHS: std::cell::RefCell<Previews<(), f64>> =
                std::cell::RefCell::new(Previews::new());
        }
        let seconds = LENGTHS.with_borrow_mut(|cache| {
            cache.get(samples_root().join(path), (), || {
                let s = sample(path)?;
                Some(s.l.len() as f64 / s.sr as f64)
            })
        });
        if let Some(secs) = seconds {
            return secs * p["tempo"].as_f64().unwrap_or(120.0) / 60.0;
        }
    }
    bpb
}

pub fn samples_root() -> std::path::PathBuf {
    music_root().join("samples")
}

pub(crate) fn music_root() -> std::path::PathBuf {
    crate::profile::root().join("music")
}

pub fn sample(rel: &str) -> Option<Arc<Sample>> {
    if rel.is_empty() {
        return None;
    }
    sample_file(&samples_root().join(rel))
}

pub(super) fn sample_file(path: &std::path::Path) -> Option<Arc<Sample>> {
    static SAMPLES: super::file_cache::Files<Sample> = super::file_cache::Files::new();
    SAMPLES.get(path, |p| read_wav(p).ok())
}

#[cfg(test)]
thread_local! {
    static WAV_DECODES: std::cell::Cell<usize> = const { std::cell::Cell::new(0) };
}

pub(super) fn read_wav(path: &std::path::Path) -> Result<Sample, String> {
    #[cfg(test)]
    WAV_DECODES.with(|n| n.set(n.get() + 1));
    let mut reader = hound::WavReader::open(path).map_err(|e| e.to_string())?;
    let spec = reader.spec();
    let ch = usize::from(spec.channels);
    let capacity = (reader.duration() as usize).min(1 << 20);
    let mut l = Vec::with_capacity(capacity);
    let mut rr = Vec::with_capacity(capacity);
    super::pcm::visit(&mut reader, usize::MAX, |channel, value| match channel {
        0 => l.push(value),
        1 => rr.push(value),
        _ => {}
    })?;
    let mut sr = spec.sample_rate;
    if sr != super::interp::PROJECT_SR && sr > 0 {
        l = super::interp::resample(&l, sr, super::interp::PROJECT_SR);
        if ch > 1 {
            rr = super::interp::resample(&rr, sr, super::interp::PROJECT_SR);
        }
        sr = super::interp::PROJECT_SR;
    }
    if ch == 1 {
        rr.clone_from(&l);
    }
    let peak = l
        .iter()
        .chain(rr.iter())
        .fold(0.0f32, |m, x| m.max(x.abs()));
    Ok(Sample { sr, l, r: rr, peak })
}

pub(crate) fn auto_warp(c: &Value, secs: f64) -> bool {
    c.get("take").is_none()
        && c["warp"].as_bool() != Some(false)
        && c.get("src_bpm").is_some()
        && secs <= 30.0
}

pub fn gen_of(t: &Value) -> Gen {
    let inst = txt(&t["instrument"]);
    match inst.as_str() {
        "сэмплер" => {
            let name = txt(&t["sample"]);
            if let Some(s) = sample(&name) {
                let o = &t["sampler"];
                let f = |k: &str, d: f64| o[k].as_f64().unwrap_or(d) as f32;
                return Gen::Sampler(
                    s,
                    SamplerOpts {
                        root: t["root"].as_u64().unwrap_or(60).min(127) as u8,
                        start: f("start", 0.0).clamp(0.0, 1.0),
                        end: f("end", 1.0).clamp(0.0, 1.0),
                        reverse: o["reverse"].as_bool() == Some(true),
                        normalize: o["normalize"].as_bool() == Some(true),
                        a: f("a", 0.001).max(0.0005),
                        d: f("d", 0.0).max(0.0),
                        s: f("s", 1.0).clamp(0.0, 1.0),
                        r: f("r", 0.05).max(0.002),
                        fixed: o["fixed"].as_bool() == Some(true),
                        slices: o["slices"]
                            .as_array()
                            .map(|a| {
                                a.iter()
                                    .filter_map(|v| v.as_f64())
                                    .map(|v| v.clamp(0.0, 1.0) as f32)
                                    .collect()
                            })
                            .unwrap_or_default(),
                        oneshot: o["oneshot"].as_bool() == Some(true),
                        chokes: o["chokes"]
                            .as_array()
                            .map(|a| {
                                a.iter()
                                    .map(|v| v.as_u64().unwrap_or(0).min(255) as u8)
                                    .collect()
                            })
                            .unwrap_or_default(),
                    },
                );
            }
            Gen::MissingSample(name)
        }
        "синт" => {
            let p = Patch::from_json(&t["patch"]);
            super::synth::table(&p.osc[0].table);
            super::synth::table(&p.osc[1].table);
            Gen::Synth(Arc::new(p))
        }
        "элизиум" => {
            let id = txt(&t["ely"]["id"]);
            if !super::voice::is_native(&id) {
                return Gen::Silent;
            }
            super::voice::prepare(&id);
            Gen::Faust(id, faust_params(t))
        }
        "vst" => match super::browser::vst_path(&txt(&t["vst"]["plugin"])) {
            Some(path) => Gen::Vst3(
                path.to_string_lossy().to_string(),
                Arc::new(vst_state(t)),
                vst_params(t),
            ),
            None => Gen::MissingVst(txt(&t["vst"]["plugin"])),
        },
        "ударные" => Gen::Gm {
            program: 0,
            drums: true,
        },
        "запись" => Gen::Silent,
        other => Gen::Gm {
            program: super::engine::program(other).0,
            drums: false,
        },
    }
}

pub fn vst_params(track: &Value) -> Vec<(u32, f64)> {
    let v = if track["vst"].is_object() {
        &track["vst"]
    } else {
        track
    };
    v["p3"]
        .as_object()
        .into_iter()
        .flatten()
        .filter_map(|(k, v)| Some((k.parse().ok()?, v.as_f64()?.clamp(0.0, 1.0))))
        .collect()
}

pub fn vst_state(track: &Value) -> (Vec<u8>, Vec<u8>) {
    use base64::Engine as _;
    let v = if track["vst"].is_object() {
        &track["vst"]
    } else {
        track
    };
    let d = |k: &str| {
        base64::engine::general_purpose::STANDARD
            .decode(txt(&v["state3"][k]))
            .unwrap_or_default()
    };
    (d("c"), d("e"))
}

pub fn faust_params(track: &Value) -> Vec<(String, f32)> {
    track["ely"]["params"]
        .as_object()
        .into_iter()
        .flatten()
        .filter_map(|(key, value)| Some((key.clone(), value.as_f64()? as f32)))
        .collect()
}

pub fn build(p: &Value, mode: &Mode, solo_ch: &[bool], solo_ins: &[bool]) -> Project {
    let bpb = beats_per_bar(p);
    let tracks: Vec<Value> = p["tracks"].as_array().cloned().unwrap_or_default();
    let n_ins = p["mixer"]["inserts"]
        .as_array()
        .map(|a| a.len())
        .unwrap_or(0);
    let mut chans: Vec<ChanDef> = tracks
        .iter()
        .enumerate()
        .map(|(i, t)| ChanDef {
            generator: gen_of(t),
            vol: t["volume"].as_f64().unwrap_or(0.8) as f32,
            pan: t["pan"].as_f64().unwrap_or(0.0) as f32,
            mute: t["mute"].as_bool() == Some(true),
            solo: solo_ch.get(i).copied().unwrap_or(false),
            insert: t["insert"]
                .as_u64()
                .map(|x| x as usize)
                .filter(|x| *x <= n_ins)
                .unwrap_or(0),
            cut: t["cut"].as_u64().unwrap_or(0).min(255) as u8,
            cut_by: t["cut_by"].as_u64().unwrap_or(0).min(255) as u8,
        })
        .collect();
    let key = super::shelf::active_key(p);
    let mut inserts = vec![InsertDef::from_json(&p["mixer"]["master"], false).with_key(&key)];
    inserts[0].to_master = false;
    inserts[0].sends.clear();
    if let Some(a) = p["mixer"]["inserts"].as_array() {
        for (i, v) in a.iter().enumerate() {
            inserts.push(
                InsertDef::from_json(v, solo_ins.get(i + 1).copied().unwrap_or(false))
                    .with_key(&key),
            );
        }
    }
    let swing = p["rack"]["swing"].as_f64().unwrap_or(0.0).clamp(0.0, 1.0);
    let swung = |st: f64| {
        let k = st * 4.0;
        if swing > 0.0 && (k - k.round()).abs() < 0.01 && (k.round() as i64) % 2 == 1 {
            st + swing * 0.0833
        } else {
            st
        }
    };
    let mut notes: Vec<Vec<NoteEv>> = vec![Vec::new(); chans.len()];
    let mut props: Vec<Vec<NoteX>> = vec![Vec::new(); chans.len()];
    let mut audio = Vec::new();
    let mut autos = Vec::new();
    let length;
    match mode {
        Mode::Pattern(id) => {
            let pat = pattern(p, *id).cloned().unwrap_or(Value::Null);
            length = pattern_len(p, *id);
            for n in pat["notes"].as_array().cloned().unwrap_or_default() {
                let i = n["track"].as_u64().unwrap_or(0) as usize;
                if n["mute"].as_bool() == Some(true) {
                    continue;
                }
                if let Some(v) = notes.get_mut(i) {
                    let mut e = note_tuple(&n);
                    e.0 = swung(e.0);
                    v.push(e);
                    props[i].push(NoteX::of(&n));
                }
            }
        }
        Mode::Song => {
            let mut len = bpb;
            let lane_mute: Vec<bool> = p["playlist"]["tracks"]
                .as_array()
                .map(|a| {
                    a.iter()
                        .map(|t| t["mute"].as_bool() == Some(true))
                        .collect()
                })
                .unwrap_or_default();
            let tempo = p["tempo"].as_f64().unwrap_or(120.0);
            for c in p["clips"].as_array().cloned().unwrap_or_default() {
                let lane = c["lane"].as_u64().unwrap_or(0) as usize;
                if c["mute"].as_bool() == Some(true)
                    || lane_mute.get(lane).copied().unwrap_or(false)
                {
                    continue;
                }
                let start = c["start"].as_f64().unwrap_or(0.0).max(0.0);
                let clen = clip_beats(p, &c);
                let offset = c["offset"].as_f64().unwrap_or(0.0).max(0.0);
                if c.get("pattern").is_some() {
                    let Some(pat) = pattern(p, c["pattern"].as_i64().unwrap_or(-1)) else {
                        continue;
                    };
                    for n in pat["notes"].as_array().cloned().unwrap_or_default() {
                        let i = n["track"].as_u64().unwrap_or(0) as usize;
                        if n["mute"].as_bool() == Some(true) {
                            continue;
                        }
                        let (st, du, k, v) = note_tuple(&n);
                        let at = swung(st) - offset;
                        if i < notes.len() && (-1e-9..clen - 1e-9).contains(&at) {
                            notes[i].push((start + at, du, k, v));
                            props[i].push(NoteX::of(&n));
                        }
                    }
                } else if c.get("path").is_some() {
                    if let Some(s) = sample(&txt(&c["path"])) {
                        let loop_a = c["loop_a"].as_f64().unwrap_or(0.0).clamp(0.0, 1.0) as f32;
                        let loop_b = c["loop_b"].as_f64().unwrap_or(1.0).clamp(0.0, 1.0) as f32;
                        let rel = txt(&c["path"]);
                        let full = if rel.starts_with('/') {
                            std::path::PathBuf::from(&rel)
                        } else {
                            samples_root().join(&rel)
                        };
                        let tonal = super::shelf::cached(&full).is_some_and(|card| {
                            matches!(
                                card.kind,
                                super::shelf::Kind::Tone | super::shelf::Kind::Oneshot
                            )
                        });
                        let mut warps: Vec<f32> = c["warps"]
                            .as_array()
                            .map(|marks| {
                                marks
                                    .iter()
                                    .filter_map(|v| v.as_f64().map(|x| x as f32))
                                    .collect()
                            })
                            .unwrap_or_default();
                        let secs = s.l.len() as f64 / s.sr.max(1) as f64;
                        if warps.len() < 2 && auto_warp(&c, secs) {
                            let mono = || -> Vec<f32> {
                                s.l.iter()
                                    .zip(s.r.iter())
                                    .map(|(l, r)| (l + r) * 0.5)
                                    .collect()
                            };
                            let drift = match super::shelf::cached(&full) {
                                Some(card) => card.drift,
                                None => super::shelf::card_for(&full, &mono(), s.sr).drift,
                            };
                            if drift {
                                warps = super::stretch::detect_slices(&mono(), s.sr);
                                if warps.len() >= super::stretch::MAX_SLICES {
                                    warps.clear();
                                }
                            }
                        }
                        let read_fade = |key: &str| c[key].as_f64().unwrap_or(0.0).clamp(0.0, clen);
                        audio.push(AudioDef {
                            sample: s,
                            start,
                            offset,
                            len: clen,
                            fade_in: read_fade("fade_in"),
                            fade_out: read_fade("fade_out"),
                            gain: c["gain"].as_f64().unwrap_or(1.0) as f32,
                            pan: c["pan"].as_f64().unwrap_or(0.0).clamp(-1.0, 1.0) as f32,
                            insert: c["insert"]
                                .as_u64()
                                .map(|x| x as usize)
                                .filter(|x| *x <= n_ins)
                                .unwrap_or(0),
                            pitch: c["pitch"].as_f64().unwrap_or(0.0).clamp(-24.0, 24.0) as f32,
                            speed: c["speed"].as_f64().unwrap_or(1.0).clamp(0.25, 4.0) as f32,
                            loop_on: c["loop"].as_bool() == Some(true),
                            loop_a,
                            loop_b,
                            warps,
                            tonal,
                        });
                    }
                } else if c.get("auto").is_some()
                    && let Some(target) = Target::parse(&txt(&c["auto"]["target"]))
                {
                    let points = automation_points(&c);
                    autos.push(AutoDef {
                        target,
                        start,
                        len: clen,
                        offset,
                        points,
                    });
                }
                len = len.max(((start + clen) / bpb).ceil() * bpb);
            }
            let _ = tempo;
            length = len;
        }
    }
    let marker_end = if matches!(mode, Mode::Pattern(_)) {
        0.0
    } else {
        p["playlist"]["markers"]
            .as_array()
            .into_iter()
            .flatten()
            .filter(|m| m.get("tempo").is_some() || m.get("meter").is_some())
            .fold(0.0f64, |end, m| {
                end.max(m["beat"].as_f64().unwrap_or(0.0) + bpb)
            })
    };
    let length = length.max(marker_end);
    if matches!(mode, Mode::Song) {
        autos.extend(tempo_marker_autos(p, length));
    }
    for (v, x) in notes.iter_mut().zip(props.iter_mut()) {
        if x.iter().all(NoteX::neutral) {
            x.clear();
            v.sort_by(|a, b| a.0.total_cmp(&b.0));
            continue;
        }
        let mut both: Vec<(NoteEv, NoteX)> = v.drain(..).zip(x.drain(..)).collect();
        both.sort_by(|a, b| a.0.0.total_cmp(&b.0.0));
        (*v, *x) = both.into_iter().unzip();
    }
    let mut meters = Vec::new();
    if matches!(mode, Mode::Song) {
        for m in p["playlist"]["markers"].as_array().into_iter().flatten() {
            if let (Some(at), Some([_, _])) =
                (m["beat"].as_f64(), m["meter"].as_array().map(Vec::as_slice))
            {
                meters.push((at.max(0.0), meter_of(m)));
            }
        }
        meters.sort_by(|a, b| a.0.total_cmp(&b.0));
    }
    let bars = if !meters.is_empty() {
        bar_lines(p, length + 64.0)
    } else {
        Vec::new()
    };
    if matches!(mode, Mode::Song) {
        super::freeze::splice(&tracks, &mut chans, &mut notes, &mut audio);
    }
    Project {
        tempo: p["tempo"].as_f64().unwrap_or(120.0),
        meter: meter_of(p),
        meters,
        length,
        chans,
        notes,
        props,
        inserts,
        audio,
        autos,
        bars,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    fn cache_fixture(label: &str, len: usize) -> std::path::PathBuf {
        use hound::{SampleFormat, WavSpec, WavWriter};
        let path = std::env::temp_dir().join(format!("ely-ir-{}-{label}.wav", std::process::id()));
        let mut wav = WavWriter::create(
            &path,
            WavSpec {
                channels: 1,
                sample_rate: 48_000,
                bits_per_sample: 16,
                sample_format: SampleFormat::Int,
            },
        )
        .unwrap();
        for _ in 0..len {
            wav.write_sample(8000i16).unwrap();
        }
        wav.finalize().unwrap();
        path
    }

    #[test]
    fn piano_edit_reuses_clip_previews_and_invalidates_replaced_files() {
        let path = cache_fixture("clip-preview", 4800);
        let file = path.to_str().unwrap();
        let p = json!({"tempo":120});
        let clip = json!({"path":file});
        let preview = |start, len| super::super::project::preview_wave(file, start, len);
        let original = preview(0.0, 0.1);
        assert_eq!(original.len(), 160);
        assert_eq!(clip_beats(&p, &clip), 0.2);
        let decodes = WAV_DECODES.with(|n| n.get());
        for _ in 0..4 {
            assert_eq!(preview(0.0, 0.1), original);
            assert_eq!(clip_beats(&p, &clip), 0.2);
        }
        assert_eq!(WAV_DECODES.with(|n| n.get()), decodes);
        assert!(preview(0.15, 0.05).is_empty());
        assert_ne!(preview(0.0, 0.2), original);
        cache_fixture("clip-preview", 2400);
        assert_ne!(preview(0.0, 0.1), original);
        assert_eq!(clip_beats(&p, &clip), 0.1);
        std::fs::remove_file(path.clone()).unwrap();
        assert!(preview(0.0, 0.1).is_empty());
        assert_eq!(clip_beats(&p, &clip), 4.0);
    }

    #[test]
    fn samples_refresh_and_do_not_survive_their_owners() {
        let path = cache_fixture("sampler", 120);
        let file = path.to_str().unwrap();
        let loaded = sample(file).unwrap();
        assert!(Arc::ptr_eq(&loaded, &sample(file).unwrap()));
        let weak = Arc::downgrade(&loaded);
        drop(loaded);
        cache_fixture("sampler", 257);
        let replacement = sample(file).unwrap();
        std::fs::remove_file(&path).unwrap();
        assert_eq!(replacement.l.len(), 257);
        assert!(weak.upgrade().is_none());
        assert!(sample(file).is_none());
    }

    #[test]
    fn wav_reader_rejects_nonfinite_or_partial_frames() {
        use hound::{SampleFormat, WavSpec, WavWriter};
        let path = cache_fixture("broken", 120);
        let len = path.metadata().unwrap().len();
        std::fs::File::options()
            .write(true)
            .open(&path)
            .unwrap()
            .set_len(len - 3)
            .unwrap();
        let partial = read_wav(&path);
        let mut writer = WavWriter::create(
            &path,
            WavSpec {
                channels: 1,
                sample_rate: 48_000,
                bits_per_sample: 32,
                sample_format: SampleFormat::Float,
            },
        )
        .unwrap();
        writer.write_sample(f32::NAN).unwrap();
        writer.finalize().unwrap();
        let nonfinite = read_wav(&path);
        std::fs::remove_file(&path).unwrap();
        assert!(partial.is_err());
        assert!(nonfinite.is_err());
    }

    fn piece() -> Value {
        json!({
            "tempo": 100, "meter": [4, 4],
            "tracks": [
                { "name": "Бас", "instrument": "бас", "insert": 1, "notes": [{ "pitch": 40, "start": 0, "dur": 1, "vel": 90 }] },
                { "name": "Хэт", "instrument": "ударные", "insert": 7 }
            ],
            "patterns": [{ "id": 1, "name": "А", "beats": 4, "notes": [
                { "track": 0, "pitch": 43, "start": 0, "dur": 0.5, "vel": 100 },
                { "track": 1, "pitch": 42, "start": 0.25, "dur": 0.25, "vel": 100 },
                { "track": 0, "pitch": 45, "start": 3, "dur": 0.5, "vel": 100 }
            ] }],
            "clips": [
                { "pattern": 1, "start": 8, "lane": 3 },
                { "pattern": 1, "start": 16, "lane": 5, "offset": 2, "beats": 2 },
                { "pattern": 1, "start": 24, "lane": 2 },
                { "auto": { "target": "ins:1:vol", "points": [[0, 0.0], [4, 1.0]] }, "start": 0, "beats": 4, "lane": 9 }
            ],
            "playlist": { "tracks": [{}, {}, { "mute": true }] },
            "mixer": { "inserts": [{ "name": "Бас", "fx": [{ "type": "comp", "p": { "ratio": 50 } }], "sends": [{ "to": 2, "level": 0.0 }] }, { "name": "Шина" }] },
            "rack": { "swing": 0.5 }
        })
    }

    #[test]
    fn song_is_decoupled() {
        let pr = build(&piece(), &Mode::Song, &[], &[]);
        let starts: Vec<f64> = pr.notes[0].iter().map(|n| n.0).collect();
        assert_eq!(starts, vec![8.0, 11.0, 17.0]);
        assert!((pr.notes[1][0].0 - (8.25 + 0.5 * 0.0833)).abs() < 1e-6);
        assert_eq!(pr.chans[0].insert, 1);
        assert_eq!(pr.chans[1].insert, 0, "нет такой вставки — в мастер");
        assert_eq!(pr.inserts.len(), 3);
        assert_eq!(pr.inserts[1].fx[0].p[1], 20.0, "ручка прижата к пределу");
        assert_eq!(pr.inserts[1].sends, vec![(2, 0.0)]);
        assert_eq!(pr.autos[0].at(2.0), Some(0.5));
        assert_eq!(
            pr.length, 20.0,
            "клип на приглушённой дорожке длину не тянет"
        );
    }

    #[test]
    fn pattern_mode_loops_one_pattern() {
        let pr = build(&piece(), &Mode::Pattern(1), &[], &[]);
        assert_eq!(pr.length, 4.0);
        assert_eq!(pr.notes[0].len(), 2);
        assert!(pr.audio.is_empty() && pr.autos.is_empty());
    }

    #[test]
    fn targets_parse() {
        assert_eq!(
            Target::parse("ins:3:fx:0:p:1"),
            Some(Target::FxParam(3, 0, 1))
        );
        assert_eq!(Target::parse("ch:2:pan"), Some(Target::ChanPan(2)));
        assert_eq!(Target::parse("бред"), None);
        assert_eq!(Target::parse("tempo"), Some(Target::Tempo));
        let target = Target::parse("ely:2:sirin:f1_cut").unwrap();
        assert_eq!(target.label(), "3 · Сейрен · Cutoff");
        let clip = AutoDef {
            target,
            start: 4.0,
            len: 2.0,
            offset: 1.0,
            points: vec![(0.0, 0.0), (4.0, 1.0)],
        };
        assert_eq!(clip.at(3.5), None);
        assert_eq!(clip.at(4.0), Some(0.25));
        assert_eq!(clip.at(5.0), Some(0.5));
    }

    #[test]
    fn trimmed_automation_projects_clip_time() {
        let p = json!({"meter": [4, 4], "clips": [{
            "auto": {"target": "ely:0:sirin:f_cut", "points": [[0, 0], [4, 1]]},
            "start": 1, "lane": 0, "offset": 2, "beats": 2
        }]});
        let project = build(&p, &Mode::Song, &[], &[]);
        assert_eq!(project.autos[0].at(1.0), Some(0.5));
        assert_eq!(project.autos[0].at(2.0), Some(0.75));
        assert_eq!(project.autos[0].at(3.0), None);
    }
}

#[cfg(test)]
mod tempo_map_tests {
    use super::*;

    use serde_json::json;

    #[test]
    fn only_a_fitted_short_loop_is_warped_by_itself() {
        let take = json!({"path": "Правки/take-1.wav", "take": 1, "speed": 1.0});
        assert!(!auto_warp(&take, 40.0));
        assert!(
            !auto_warp(&json!({"path": "a.wav", "take": 1, "src_bpm": 72.0}), 8.0),
            "дубль — никогда"
        );
        assert!(
            !auto_warp(&json!({"path": "a.wav", "speed": 1.0}), 8.0),
            "не подгоняли — как есть"
        );
        assert!(
            !auto_warp(&json!({"path": "a.wav", "src_bpm": 120.0}), 95.0),
            "длинный файл — не луп"
        );
        assert!(auto_warp(
            &json!({"path": "loop.wav", "src_bpm": 120.0, "speed": 1.04}),
            8.0
        ));
        assert!(!auto_warp(
            &json!({"path": "loop.wav", "src_bpm": 120.0, "warp": false}),
            8.0
        ));
    }

    #[test]
    fn wav_44k_loads_at_48k_in_tune() {
        let dir = std::env::temp_dir().join(format!("daw-sr-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("tone44.wav");
        let spec = hound::WavSpec {
            channels: 2,
            sample_rate: 44_100,
            bits_per_sample: 16,
            sample_format: hound::SampleFormat::Int,
        };
        let mut w = hound::WavWriter::create(&path, spec).unwrap();
        for i in 0..44_100 {
            let v = ((std::f32::consts::TAU * 440.0 * i as f32 / 44_100.0).sin() * 16_000.0) as i16;
            w.write_sample(v).unwrap();
            w.write_sample(v).unwrap();
        }
        w.finalize().unwrap();
        let s = read_wav(&path).unwrap();
        let _ = std::fs::remove_dir_all(&dir);
        assert_eq!(s.sr, 48_000);
        assert!((s.l.len() as i64 - 48_000).abs() <= 1, "{}", s.l.len());
        let mid = &s.l[12_000..36_000];
        let zero = mid
            .windows(2)
            .filter(|p| (p[0] < 0.0) != (p[1] < 0.0))
            .count();
        assert!((zero as i64 - 440).abs() <= 2, "переходов {zero}");
    }

    #[test]
    fn tempo_clip_bends_time_and_holds_after_it() {
        let mut p = Project {
            tempo: 120.0,
            meter: (4, 4),
            length: 32.0,
            chans: vec![],
            notes: vec![],
            props: vec![],
            inserts: vec![],
            audio: vec![],
            autos: vec![],
            meters: vec![],
            bars: vec![],
        };
        assert!((p.seconds_at(8.0) - 4.0).abs() < 1e-9, "без клипа — ровно");
        let v = tempo_norm(60.0);
        p.autos.push(AutoDef {
            target: Target::Tempo,
            start: 4.0,
            len: 4.0,
            offset: 0.0,
            points: vec![(0.0, v), (4.0, v)],
        });
        assert_eq!(p.tempo_at(2.0), 120.0);
        assert!((p.tempo_at(6.0) - 60.0).abs() < 0.01);
        assert!(
            (p.tempo_at(20.0) - 60.0).abs() < 0.01,
            "после клипа держится последнее"
        );
        assert!(
            (p.seconds_at(8.0) - 6.0).abs() < 0.01,
            "{}",
            p.seconds_at(8.0)
        );
    }
    #[test]
    fn tempo_markers_drive_the_transport_as_steps() {
        let p = serde_json::json!({"tempo": 120, "meter": [4, 4], "playlist": {"markers": [
            {"beat": 4.0, "name": "Медленно", "tempo": 60.0},
            {"beat": 8.0, "name": "Быстро", "tempo": 180.0}
        ]}});
        let project = super::build(&p, &Mode::Song, &[], &[]);
        assert_eq!(project.tempo_at(2.0), 120.0);
        assert!((project.tempo_at(4.0) - 60.0).abs() < 0.001);
        assert!((project.tempo_at(8.0) - 180.0).abs() < 0.001);
        assert!((project.tempo_at(20.0) - 180.0).abs() < 0.001);
        assert!(project.length >= 12.0);
    }
}

#[cfg(test)]
mod meter_tests {
    use super::*;

    #[test]
    fn meter_marker_changes_the_bar_length_from_there() {
        let p = serde_json::json!({"meter": [4, 4], "playlist": {"markers": [
            {"beat": 8.0, "name": "Вальс", "meter": [3, 4]},
            {"beat": 14.0, "name": "Назад", "meter": [4, 4]},
        ]}});
        assert_eq!(meter_map(&p), vec![(0.0, 4.0), (8.0, 3.0), (14.0, 4.0)]);
        assert_eq!(bar_lines(&p, 20.0), vec![0.0, 4.0, 8.0, 11.0, 14.0, 18.0]);
        assert_eq!(meter_beats(6.0, 8.0), 3.0);
    }
}
