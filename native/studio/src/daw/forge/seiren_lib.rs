//! Seiren lib — DAW.
use super::*;

impl B {
    fn mm(self, n: u8, src: Source, dst: Dest, amt: f32) -> Self {
        self.s(&format!("m{n}_src"), ix(&Source::ALL, src))
            .s(&format!("m{n}_dst"), dst as usize as f32)
            .s(&format!("m{n}_amt"), amt)
            .s(&format!("m{n}_bi"), 0.0)
    }
    fn mb(self, n: u8, src: Source, dst: Dest, amt: f32) -> Self {
        self.mm(n, src, dst, amt).s(&format!("m{n}_bi"), 1.0)
    }
    fn a(self, table: &str, pos: f32) -> Self {
        self.table("a", table).s("a_pos", pos)
    }
    fn b(self, table: &str, pos: f32, semi: f32, level: f32) -> Self {
        self.s("b_on", 1.0)
            .table("b", table)
            .s("b_pos", pos)
            .s("b_semi", semi)
            .s("b_level", level)
    }
    fn uni(self, osc: &str, n: f32, det: f32) -> Self {
        self.s(&format!("{osc}_uni"), n)
            .s(&format!("{osc}_det"), det)
    }
    fn sub(self, level: f32, oct: f32) -> Self {
        self.s("sub_on", 1.0)
            .s("sub_level", level)
            .s("sub_oct", oct)
            .s("sub_route", 4.0)
    }
    fn nz(self, kind: usize, level: f32, color: f32) -> Self {
        self.s("noise_on", 1.0)
            .s("noise_type", kind as f32)
            .s("noise_level", level)
            .s("noise_color", color)
    }
    fn f1(self, k: Kind, cut: f32, res: f32) -> Self {
        self.filt("f1", k, cut, res)
    }
    fn fenv(self, amt: f32, a: f32, d: f32, s: f32, r: f32) -> Self {
        self.s("f1_env", amt).env("e2", a, d, s, r)
    }
    fn amp(self, a: f32, d: f32, s: f32, r: f32) -> Self {
        self.env("e1", a, d, s, r)
    }
    fn l(self, i: u8, shape: LfoShape, beat: &str) -> Self {
        self.lfo(i, shape, beat)
    }
    fn lhz(self, i: u8, shape: LfoShape, hz: f32) -> Self {
        self.lfo_hz(i, shape, hz)
    }
    fn mono(self, glide: f32) -> Self {
        self.s("mono", 1.0).s("legato", 1.0).s("glide", glide)
    }
    fn pha(self, mix: f32) -> Self {
        self.s("fx_ph_on", 1.0).s("fx_ph_mix", mix)
    }
    fn dim(self, mix: f32) -> Self {
        self.s("fx_dim_on", 1.0).s("fx_dim_mix", mix)
    }
    fn conv(self, ir: usize, mix: f32) -> Self {
        self.s("fx_cv_on", 1.0)
            .s("fx_cv_ir", ir as f32)
            .s("fx_cv_mix", mix)
    }
    fn rvt(self, kind: f32, mix: f32, decay: f32) -> Self {
        self.reverb(mix, decay).s("fx_rv_type", kind)
    }
    fn grains(self, src: usize, pos: f32, density: f32, len: f32, scan: f32) -> Self {
        self.s("c_on", 1.0)
            .s("c_mode", 0.0)
            .s("c_src", src as f32)
            .s("c_pos", pos)
            .s("c_density", density)
            .s("c_len", len)
            .s("c_scan", scan)
    }
    fn spec(self, src: usize, pos: f32, scan: f32, warp: f32, amt: f32) -> Self {
        self.s("c_on", 1.0)
            .s("c_mode", 5.0)
            .s("c_src", src as f32)
            .s("c_pos", pos)
            .s("c_scan", scan)
            .s("c_swarp", warp)
            .s("c_samt", amt)
    }
    fn smp(self, src: usize, mode: f32, pos: f32) -> Self {
        self.s("c_on", 1.0)
            .s("c_mode", mode)
            .s("c_src", src as f32)
            .s("c_pos", pos)
    }
    fn stack(self, osc: &str, kind: f32) -> Self {
        self.s(&format!("{osc}_stack"), kind)
    }
}

fn bass() -> B {
    B::new()
        .s("mono", 1.0)
        .s("poly", 1.0)
        .amp(0.002, 0.3, 1.0, 0.08)
        .s("vol", 0.7)
        .s("a_rand", 0.0)
        .lvl(-11.0)
}
fn lead() -> B {
    B::new().mono(0.04).amp(0.004, 0.4, 0.85, 0.2).lvl(-13.0)
}
fn pad() -> B {
    B::new().s("poly", 12.0).amp(0.7, 1.0, 0.85, 1.8).lvl(-17.0)
}
fn pluck() -> B {
    B::new()
        .s("poly", 12.0)
        .amp(0.001, 0.45, 0.0, 0.35)
        .lvl(-15.0)
}
fn keys() -> B {
    B::new()
        .s("poly", 16.0)
        .amp(0.002, 1.4, 0.25, 0.45)
        .lvl(-15.0)
}
fn stab() -> B {
    B::new()
        .s("poly", 12.0)
        .amp(0.001, 0.28, 0.0, 0.22)
        .lvl(-14.0)
}
fn arp() -> B {
    B::new()
        .s("poly", 8.0)
        .amp(0.002, 0.25, 0.4, 0.18)
        .lvl(-15.0)
}
fn atm() -> B {
    B::new().s("poly", 8.0).amp(1.2, 2.0, 0.9, 3.0).lvl(-18.0)
}

pub fn library() -> Vec<(String, Kv)> {
    use Dest::*;
    use Kind::*;
    use LfoShape::*;
    use Shape as S;
    use Source::*;
    use Warp::*;
    let mut out: Vec<(String, Kv)> = Vec::new();
    let mut add = |cat: &str, list: Vec<(&str, B)>| {
        for (n, b) in list {
            out.push((format!("{cat} · {n}"), b.done()));
        }
    };

    add(
        "Бас",
        vec![
            (
                "Рис классический",
                bass()
                    .a("analog", 0.66)
                    .uni("a", 4.0, 0.12)
                    .b("analog", 0.66, 0.0, 0.7)
                    .s("b_fine", 9.0)
                    .f1(Lp24, 900.0, 0.25)
                    .sub(0.5, -1.0)
                    .chorus(0.2),
            ),
            (
                "Рис нейро",
                bass()
                    .a("analog", 0.66)
                    .uni("a", 6.0, 0.22)
                    .f1(Ladder18, 1400.0, 0.3)
                    .lhz(1, Smooth, 0.4)
                    .mb(1, Lfo1, F1Cut, 0.15)
                    .pha(0.4)
                    .sub(0.5, -1.0)
                    .ott(0.3),
            ),
            (
                "FM-удар",
                bass()
                    .a("analog", 0.0)
                    .warp("a", PdSub, 0.5)
                    .fenv(0.0, 0.001, 0.2, 0.0, 0.1)
                    .mm(1, Env2, AWarp, 0.5)
                    .sub(0.6, -1.0)
                    .dist(S::Tube, 0.3, 0.0),
            ),
            (
                "Синк-зуб",
                bass()
                    .a("sync", 0.2)
                    .mm(1, Env2, APos, 0.6)
                    .env("e2", 0.001, 0.25, 0.1, 0.1)
                    .f1(Lp24, 3000.0, 0.2)
                    .sub(0.5, -1.0),
            ),
            (
                "ШИМ-резина",
                bass()
                    .a("pwm", 0.3)
                    .lhz(1, Tri, 0.8)
                    .mb(1, Lfo1, APos, 0.25)
                    .f1(Lp24, 1200.0, 0.35)
                    .fenv(0.3, 0.001, 0.2, 0.2, 0.1)
                    .sub(0.4, -1.0),
            ),
            (
                "Говорящий",
                bass()
                    .a("formant", 0.3)
                    .f1(Formant, 2000.0, 0.6)
                    .l(1, Yau, "1/4")
                    .mm(1, Lfo1, F1Cut, 0.35)
                    .mm(2, Lfo1, APos, 0.4)
                    .sub(0.5, -1.0)
                    .dist(S::Soft, 0.3, 0.0),
            ),
            (
                "Гребёнчатый",
                bass()
                    .a("analog", 0.66)
                    .f1(CombPlus, 220.0, 0.75)
                    .s("f1_key", 1.0)
                    .fenv(0.25, 0.001, 0.3, 0.0, 0.1)
                    .sub(0.5, -1.0),
            ),
            (
                "Муг-толстяк",
                bass()
                    .a("analog", 0.66)
                    .b("analog", 1.0, -12.0, 0.6)
                    .f1(Ladder, 600.0, 0.35)
                    .fenv(0.45, 0.001, 0.25, 0.2, 0.15)
                    .sub(0.4, -1.0)
                    .vdrive(S::Tube, 0.3),
            ),
            (
                "Кислота 303",
                bass()
                    .mono(0.06)
                    .a("analog", 0.66)
                    .f1(Acid, 500.0, 0.75)
                    .fenv(0.6, 0.001, 0.18, 0.0, 0.08)
                    .dist(S::Tube, 0.35, 0.0)
                    .sub(0.2, -1.0),
            ),
            (
                "808 с глайдом",
                bass()
                    .mono(0.08)
                    .a("sub", 0.0)
                    .warp("a", DistTube, 0.4)
                    .amp(0.001, 0.9, 0.0, 0.4)
                    .env("e3", 0.001, 0.08, 0.0, 0.05)
                    .mm(1, Env3, APitch, 0.07)
                    .s("vol", 0.85),
            ),
            (
                "Гараж-орган",
                bass()
                    .a("harmonic", 0.25)
                    .f1(Lp24, 1800.0, 0.2)
                    .amp(0.002, 0.25, 0.0, 0.08)
                    .sub(0.5, -1.0)
                    .dist(S::Soft, 0.2, 0.0),
            ),
            (
                "Хаус-щипок",
                bass()
                    .a("analog", 0.66)
                    .f1(Lp24, 300.0, 0.4)
                    .fenv(0.55, 0.001, 0.16, 0.0, 0.08)
                    .amp(0.001, 0.25, 0.3, 0.1)
                    .sub(0.4, -1.0),
            ),
            (
                "Подводный",
                bass()
                    .a("analog", 0.33)
                    .f1(Lp12, 500.0, 0.2)
                    .lhz(1, Sine, 0.25)
                    .mb(1, Lfo1, F1Cut, 0.08)
                    .sub(0.7, -1.0)
                    .rvt(1.0, 0.12, 0.2),
            ),
            (
                "Фолд-рычаг",
                bass()
                    .a("fold", 0.3)
                    .mm(1, Env2, APos, 0.5)
                    .env("e2", 0.001, 0.3, 0.2, 0.1)
                    .f1(Lp24, 2500.0, 0.25)
                    .sub(0.5, -1.0),
            ),
            (
                "Цифровой",
                bass()
                    .a("digital", 0.5)
                    .warp("a", Quantize, 0.4)
                    .f1(Lp18, 2000.0, 0.3)
                    .sub(0.5, -1.0)
                    .dist(S::Downsample, 0.2, 0.0),
            ),
            (
                "Нечётный",
                bass()
                    .a("analog", 0.66)
                    .warp("a", EvenOdd, 0.8)
                    .f1(Lp24, 1500.0, 0.3)
                    .sub(0.5, -1.0),
            ),
            (
                "Кольцевой",
                bass()
                    .a("analog", 0.0)
                    .b("analog", 0.66, 7.0, 0.0)
                    .s("b_route", 5.0)
                    .warp("a", Rm, 0.6)
                    .f1(Lp24, 2500.0, 0.2)
                    .sub(0.5, -1.0),
            ),
            (
                "Вобл-лайт",
                bass()
                    .a("sawsq", 0.4)
                    .f1(Ladder, 800.0, 0.45)
                    .l(1, Sine, "1/8")
                    .mm(1, Lfo1, F1Cut, 0.3)
                    .sub(0.5, -1.0)
                    .dist(S::Tube, 0.3, 0.0),
            ),
            (
                "Перкуссионный",
                bass()
                    .a("metal", 0.2)
                    .amp(0.001, 0.18, 0.0, 0.08)
                    .f1(Lp24, 2000.0, 0.2)
                    .fenv(0.4, 0.001, 0.08, 0.0, 0.05)
                    .sub(0.6, -1.0),
            ),
            (
                "Тёплый сабовый",
                bass()
                    .a("analog", 0.33)
                    .f1(Lp12, 400.0, 0.1)
                    .sub(0.8, -1.0)
                    .vdrive(S::Tape, 0.3),
            ),
            (
                "Фазовый",
                bass()
                    .a("analog", 0.66)
                    .uni("a", 3.0, 0.1)
                    .f1(PhaseF, 600.0, 0.6)
                    .lhz(1, Tri, 0.3)
                    .mb(1, Lfo1, F1Cut, 0.2)
                    .sub(0.5, -1.0),
            ),
            (
                "Гранулярный",
                bass()
                    .a("analog", 0.0)
                    .s("a_level", 0.5)
                    .grains(2, 0.3, 40.0, 0.06, 0.0)
                    .s("c_semi", -12.0)
                    .f1(Lp24, 1500.0, 0.3)
                    .sub(0.6, -1.0),
            ),
            (
                "Октавный",
                bass()
                    .a("analog", 0.66)
                    .stack("a", 1.0)
                    .uni("a", 3.0, 0.05)
                    .f1(Lp24, 1100.0, 0.3)
                    .fenv(0.3, 0.001, 0.3, 0.3, 0.1)
                    .sub(0.5, -1.0),
            ),
            (
                "Пружинный",
                bass()
                    .a("analog", 0.66)
                    .f1(Lp24, 700.0, 0.4)
                    .fenv(0.4, 0.001, 0.2, 0.0, 0.1)
                    .conv(1, 0.25)
                    .sub(0.5, -1.0),
            ),
            (
                "Синтвейв",
                bass()
                    .a("analog", 0.66)
                    .b("analog", 0.66, 0.0, 0.6)
                    .s("b_fine", -7.0)
                    .f1(Ladder12, 900.0, 0.3)
                    .fenv(0.35, 0.001, 0.35, 0.3, 0.15)
                    .chorus(0.3)
                    .sub(0.3, -1.0),
            ),
            (
                "Ломаный",
                bass()
                    .a("tear", 0.3)
                    .mm(1, Velocity, APos, 0.5)
                    .f1(Lp24, 1600.0, 0.3)
                    .sub(0.5, -1.0)
                    .dist(S::Dirty, 0.3, 0.0),
            ),
            (
                "Квадратный чип",
                bass()
                    .a("nes", nes(2))
                    .f1(Lp12, 4000.0, 0.0)
                    .amp(0.001, 0.3, 0.6, 0.05)
                    .sub(0.4, -1.0),
            ),
            (
                "Пурр",
                bass()
                    .a("analog", 0.66)
                    .uni("a", 2.0, 0.06)
                    .f1(Lp24, 500.0, 0.3)
                    .lhz(1, Sine, 6.0)
                    .mb(1, Lfo1, F1Cut, 0.03)
                    .sub(0.6, -1.0)
                    .vdrive(S::Soft, 0.25),
            ),
            (
                "Спектральный",
                bass()
                    .a("analog", 0.0)
                    .s("a_level", 0.4)
                    .spec(4, 0.3, 0.0, 4.0, 0.3)
                    .s("c_semi", -24.0)
                    .f1(Lp24, 1800.0, 0.2)
                    .sub(0.6, -1.0),
            ),
            (
                "Резонансный шлепок",
                bass()
                    .a("sawsq", 0.3)
                    .f1(Ladder, 250.0, 0.7)
                    .fenv(0.6, 0.001, 0.12, 0.0, 0.08)
                    .amp(0.001, 0.3, 0.2, 0.1)
                    .sub(0.5, -1.0)
                    .dist(S::Tube, 0.2, 0.0),
            ),
        ],
    );

    add(
        "Лид",
        vec![
            (
                "Суперпила",
                lead()
                    .a("analog", 0.66)
                    .uni("a", 9.0, 0.3)
                    .s("a_blend", 0.7)
                    .f1(Lp24, 7000.0, 0.1)
                    .hyper(0.3)
                    .rvt(0.0, 0.2, 0.3)
                    .delay(0.1875, 0.15),
            ),
            (
                "Квадрат чистый",
                lead()
                    .a("analog", 1.0)
                    .f1(Lp12, 5000.0, 0.1)
                    .lhz(1, Sine, 5.5)
                    .s("l1_delay", 0.25)
                    .s("l1_rise", 0.3)
                    .mb(1, Lfo1, APitch, 0.002)
                    .delay(0.125, 0.15),
            ),
            (
                "Синк-лид",
                lead()
                    .a("sync", 0.3)
                    .mm(1, Env2, APos, 0.5)
                    .env("e2", 0.005, 0.5, 0.3, 0.2)
                    .uni("a", 3.0, 0.1)
                    .rvt(0.0, 0.15, 0.25),
            ),
            (
                "ШИМ-лид",
                lead()
                    .a("pwm", 0.4)
                    .lhz(1, Tri, 1.2)
                    .mb(1, Lfo1, APos, 0.25)
                    .f1(Lp24, 4500.0, 0.15)
                    .chorus(0.3),
            ),
            (
                "FM-колокол",
                lead()
                    .a("analog", 0.0)
                    .b("analog", 0.0, 19.0, 1.0)
                    .s("b_route", 5.0)
                    .warp("a", Fm, 0.35)
                    .env("e2", 0.001, 0.6, 0.2, 0.3)
                    .mm(1, Env2, AWarp, 0.4)
                    .rvt(0.0, 0.25, 0.35),
            ),
            (
                "Вокальный",
                lead()
                    .a("formant", 0.4)
                    .f1(Formant, 1500.0, 0.6)
                    .lhz(1, Smooth, 0.7)
                    .mm(1, Lfo1, F1Cut, 0.2)
                    .chorus(0.25)
                    .rvt(0.0, 0.2, 0.3),
            ),
            (
                "Визгун",
                lead()
                    .a("screech", 0.5)
                    .f1(Bp, 2500.0, 0.4)
                    .dist(S::Hard, 0.3, 0.0)
                    .ott(0.3),
            ),
            (
                "Чип-лид",
                lead()
                    .a("nes", nes(0))
                    .lhz(1, Sine, 6.0)
                    .s("l1_delay", 0.2)
                    .mb(1, Lfo1, APitch, 0.003)
                    .s("glide", 0.03),
            ),
            (
                "Свист",
                lead()
                    .a("analog", 0.0)
                    .lhz(1, Sine, 5.0)
                    .s("l1_rise", 0.4)
                    .mb(1, Lfo1, APitch, 0.003)
                    .rvt(4.0, 0.3, 0.4)
                    .delay(0.375, 0.2),
            ),
            (
                "Медный",
                lead()
                    .a("analog", 0.66)
                    .uni("a", 3.0, 0.08)
                    .f1(Lp24, 1500.0, 0.2)
                    .fenv(0.4, 0.04, 0.4, 0.4, 0.2)
                    .amp(0.03, 0.4, 0.8, 0.2)
                    .rvt(0.0, 0.15, 0.3),
            ),
            (
                "Хардстайл",
                lead()
                    .a("analog", 0.66)
                    .uni("a", 7.0, 0.25)
                    .dist(S::Hard, 0.5, 0.0)
                    .f1(Lp24, 6000.0, 0.2)
                    .rvt(0.0, 0.25, 0.4)
                    .ott(0.3),
            ),
            (
                "Глайд-моно",
                lead()
                    .mono(0.15)
                    .a("sawsq", 0.5)
                    .f1(Ladder, 2500.0, 0.3)
                    .delay(0.1875, 0.2),
            ),
            (
                "Кольцо",
                lead()
                    .a("analog", 0.66)
                    .b("analog", 0.0, 7.0, 0.0)
                    .s("b_route", 5.0)
                    .warp("a", Rm, 0.5)
                    .f1(Lp24, 5000.0, 0.1)
                    .rvt(0.0, 0.2, 0.3),
            ),
            (
                "Транс-гейт",
                lead()
                    .a("analog", 0.66)
                    .uni("a", 7.0, 0.2)
                    .l(1, Gate16, "1 bar")
                    .mm(1, Lfo1, Amp, 0.6)
                    .s("vol", 0.4)
                    .rvt(0.0, 0.25, 0.4),
            ),
            (
                "Пустотелый",
                lead()
                    .a("analog", 1.0)
                    .warp("a", EvenOdd, 0.7)
                    .f1(Lp24, 3500.0, 0.2)
                    .chorus(0.2),
            ),
            (
                "Фолд-лид",
                lead()
                    .a("fold", 0.5)
                    .mm(1, Velocity, APos, 0.4)
                    .f1(Lp24, 5000.0, 0.15)
                    .dist(S::Soft, 0.2, 0.0),
            ),
            (
                "PD-лид",
                lead()
                    .a("analog", 0.0)
                    .warp("a", SelfPd, 0.6)
                    .mm(1, Env2, AWarp, 0.3)
                    .env("e2", 0.001, 0.4, 0.3, 0.2)
                    .rvt(0.0, 0.15, 0.3),
            ),
            (
                "Кислотный лид",
                lead()
                    .a("analog", 0.66)
                    .f1(Acid, 1200.0, 0.7)
                    .fenv(0.4, 0.001, 0.3, 0.2, 0.1)
                    .dist(S::Tube, 0.3, 0.0)
                    .delay(0.1875, 0.2),
            ),
            (
                "Гитарный",
                lead()
                    .a("analog", 0.66)
                    .uni("a", 2.0, 0.05)
                    .dist(S::Stomp, 0.55, 0.0)
                    .f1(Lp24, 3500.0, 0.2)
                    .conv(3, 0.4),
            ),
            (
                "Флейта",
                lead()
                    .a("analog", 0.0)
                    .nz(0, 0.08, 0.8)
                    .s("noise_route", 0.0)
                    .f1(Lp12, 4000.0, 0.1)
                    .amp(0.06, 0.3, 0.9, 0.2)
                    .lhz(1, Sine, 5.0)
                    .s("l1_delay", 0.3)
                    .mb(1, Lfo1, APitch, 0.002)
                    .rvt(0.0, 0.2, 0.3),
            ),
            (
                "Октава вверх",
                lead()
                    .a("analog", 0.66)
                    .stack("a", 1.0)
                    .uni("a", 5.0, 0.15)
                    .f1(Lp24, 6000.0, 0.1)
                    .rvt(0.0, 0.2, 0.35),
            ),
            (
                "Грязный квадрат",
                lead()
                    .a("sawsq", 1.0)
                    .dist(S::Dirty, 0.4, 0.0)
                    .f1(Lp24, 4000.0, 0.2)
                    .ott(0.3),
            ),
            (
                "Фэйз-лид",
                lead()
                    .a("analog", 0.66)
                    .uni("a", 4.0, 0.12)
                    .pha(0.5)
                    .f1(Lp24, 5000.0, 0.1),
            ),
            (
                "Резиновый",
                lead()
                    .a("analog", 0.66)
                    .warp("a", BendPlus, 0.3)
                    .mm(1, Env2, AWarp, 0.4)
                    .env("e2", 0.001, 0.25, 0.0, 0.1)
                    .f1(Lp24, 4000.0, 0.2),
            ),
            (
                "Гармонический",
                lead()
                    .a("harmonic", 0.4)
                    .lhz(1, Tri, 0.3)
                    .mb(1, Lfo1, APos, 0.2)
                    .rvt(0.0, 0.2, 0.3)
                    .delay(0.25, 0.15),
            ),
            (
                "Спектральный лид",
                lead()
                    .a("analog", 0.66)
                    .s("a_level", 0.5)
                    .spec(1, 0.2, 0.0, 1.0, 0.6)
                    .f1(Lp24, 6000.0, 0.1)
                    .rvt(0.0, 0.2, 0.35),
            ),
            (
                "Синтвейв-лид",
                lead()
                    .a("analog", 0.66)
                    .b("pwm", 0.3, 0.0, 0.5)
                    .s("b_fine", 8.0)
                    .f1(Ladder12, 3000.0, 0.25)
                    .chorus(0.35)
                    .rvt(2.0, 0.25, 0.4)
                    .delay(0.1875, 0.2),
            ),
            (
                "Пищалка",
                lead()
                    .a("analog", 0.0)
                    .warp("a", Sync, 0.6)
                    .mm(1, Lfo1, AWarp, 0.3)
                    .lhz(1, Sine, 0.5)
                    .f1(Hp12, 300.0, 0.1),
            ),
            (
                "Лазерный",
                lead()
                    .a("sync", 0.5)
                    .env("e2", 0.001, 0.2, 0.0, 0.1)
                    .mm(1, Env2, APitch, 0.15)
                    .dist(S::Hard, 0.2, 0.0)
                    .delay(0.125, 0.25),
            ),
            (
                "Стеклянный",
                lead()
                    .a("harmonic", 0.8)
                    .f1(Hp12, 500.0, 0.1)
                    .conv(0, 0.3)
                    .rvt(4.0, 0.25, 0.5),
            ),
        ],
    );

    add(
        "Пэд",
        vec![
            (
                "Тёплый аналог",
                pad()
                    .a("analog", 0.66)
                    .uni("a", 5.0, 0.15)
                    .f1(Lp24, 1800.0, 0.2)
                    .chorus(0.35)
                    .rvt(0.0, 0.35, 0.5),
            ),
            (
                "Хор «а-о»",
                pad()
                    .a("formant", 0.2)
                    .lhz(1, Sine, 0.08)
                    .mm(1, Lfo1, APos, 0.6)
                    .f1(Formant, 1500.0, 0.5)
                    .chorus(0.3)
                    .rvt(0.0, 0.4, 0.6),
            ),
            (
                "Стеклянный",
                pad()
                    .a("harmonic", 0.7)
                    .uni("a", 3.0, 0.08)
                    .f1(Hp12, 400.0, 0.1)
                    .conv(0, 0.3)
                    .rvt(4.0, 0.4, 0.6),
            ),
            (
                "Облако зёрен",
                pad()
                    .a("analog", 0.0)
                    .s("a_level", 0.2)
                    .grains(0, 0.2, 60.0, 0.15, 0.03)
                    .s("c_rpos", 0.2)
                    .s("c_rpan", 0.8)
                    .rvt(3.0, 0.4, 0.7),
            ),
            (
                "Замороженный спектр",
                pad()
                    .a("analog", 0.0)
                    .s("a_level", 0.0)
                    .spec(0, 0.5, 0.0, 3.0, 0.5)
                    .rvt(0.0, 0.4, 0.6)
                    .dim(0.4),
            ),
            (
                "Суперпильный",
                pad()
                    .a("analog", 0.66)
                    .uni("a", 9.0, 0.28)
                    .s("a_blend", 0.75)
                    .f1(Lp24, 3500.0, 0.1)
                    .hyper(0.4)
                    .rvt(0.0, 0.4, 0.6),
            ),
            (
                "ШИМ-струны",
                pad()
                    .a("pwm", 0.3)
                    .lhz(1, Tri, 0.6)
                    .mb(1, Lfo1, APos, 0.2)
                    .f1(Lp24, 2500.0, 0.15)
                    .chorus(0.4)
                    .rvt(0.0, 0.35, 0.5),
            ),
            (
                "Тёмный дрон",
                pad()
                    .a("analog", 0.66)
                    .b("analog", 0.66, -12.0, 0.6)
                    .f1(Lp24, 500.0, 0.3)
                    .lhz(1, Smooth, 0.1)
                    .mb(1, Lfo1, F1Cut, 0.12)
                    .rvt(3.0, 0.4, 0.8),
            ),
            (
                "Ветреный",
                pad()
                    .a("analog", 0.33)
                    .nz(6, 0.4, 0.6)
                    .s("noise_route", 0.0)
                    .f1(Bp, 1200.0, 0.4)
                    .lhz(1, Smooth, 0.15)
                    .mb(1, Lfo1, F1Cut, 0.2)
                    .rvt(0.0, 0.4, 0.6),
            ),
            (
                "Фэйзерный",
                pad()
                    .a("analog", 0.66)
                    .uni("a", 4.0, 0.15)
                    .pha(0.6)
                    .f1(Lp24, 3000.0, 0.15)
                    .rvt(0.0, 0.35, 0.5),
            ),
            (
                "Эволюция",
                pad()
                    .a("growl", 0.0)
                    .lhz(1, SawUp, 0.05)
                    .mm(1, Lfo1, APos, 0.8)
                    .f1(Lp24, 2500.0, 0.2)
                    .rvt(0.0, 0.4, 0.6),
            ),
            (
                "Космос",
                pad()
                    .a("harmonic", 0.3)
                    .uni("a", 5.0, 0.1)
                    .rvt(4.0, 0.5, 0.8)
                    .delay(0.375, 0.25),
            ),
            (
                "Бездна",
                pad()
                    .a("analog", 0.33)
                    .f1(Lp12, 900.0, 0.2)
                    .rvt(3.0, 0.55, 0.9)
                    .dim(0.5),
            ),
            (
                "Металлический",
                pad()
                    .a("metal", 0.4)
                    .f1(CombPlus, 300.0, 0.6)
                    .s("f1_key", 1.0)
                    .f1(CombPlus, 300.0, 0.6)
                    .conv(2, 0.25)
                    .rvt(0.0, 0.35, 0.6),
            ),
            (
                "Винтажный",
                pad()
                    .a("analog", 0.66)
                    .b("analog", 1.0, 0.0, 0.5)
                    .s("b_fine", 6.0)
                    .f1(Ladder12, 1500.0, 0.25)
                    .chorus(0.45)
                    .rvt(2.0, 0.35, 0.5)
                    .nz(3, 0.06, 0.8),
            ),
            (
                "Пульсирующий",
                pad()
                    .a("analog", 0.66)
                    .uni("a", 5.0, 0.15)
                    .l(1, Sine, "1/4")
                    .mm(1, Lfo1, Amp, 0.4)
                    .s("vol", 0.5)
                    .rvt(0.0, 0.35, 0.5),
            ),
            (
                "Диффузный",
                pad()
                    .a("analog", 0.66)
                    .f1(Diffuser, 1200.0, 0.6)
                    .s("f1_mix", 0.5)
                    .rvt(0.0, 0.4, 0.6),
            ),
            (
                "Октавное сияние",
                pad()
                    .a("harmonic", 0.5)
                    .stack("a", 4.0)
                    .uni("a", 5.0, 0.1)
                    .f1(Lp24, 4000.0, 0.1)
                    .rvt(4.0, 0.45, 0.7),
            ),
            (
                "Дышащий",
                pad()
                    .a("analog", 0.66)
                    .f1(Lp24, 800.0, 0.3)
                    .lhz(1, Sine, 0.12)
                    .mm(1, Lfo1, F1Cut, 0.25)
                    .rvt(0.0, 0.35, 0.5),
            ),
            (
                "Плёночный",
                pad()
                    .a("analog", 0.66)
                    .uni("a", 3.0, 0.1)
                    .nz(4, 0.06, 0.9)
                    .s("drift", 0.6)
                    .dist(S::Tape, 0.25, 0.0)
                    .rvt(2.0, 0.3, 0.5),
            ),
            (
                "Хаотичный",
                pad()
                    .a("tear", 0.3)
                    .lhz(1, Lorenz, 0.2)
                    .mm(1, Lfo1, APos, 0.5)
                    .f1(Lp24, 2000.0, 0.2)
                    .rvt(0.0, 0.4, 0.6),
            ),
            (
                "Колокольный",
                pad()
                    .a("analog", 0.0)
                    .b("analog", 0.0, 24.0, 1.0)
                    .s("b_route", 5.0)
                    .warp("a", Fm, 0.25)
                    .rvt(0.0, 0.45, 0.7),
            ),
            (
                "Нечётный орган",
                pad()
                    .a("harmonic", 0.25)
                    .warp("a", EvenOdd, 0.6)
                    .chorus(0.3)
                    .rvt(1.0, 0.3, 0.4),
            ),
            (
                "Дождливый",
                pad()
                    .a("analog", 0.33)
                    .nz(5, 0.15, 0.9)
                    .s("noise_route", 3.0)
                    .f1(Lp24, 1500.0, 0.2)
                    .rvt(0.0, 0.4, 0.6),
            ),
            (
                "Шиммер",
                pad()
                    .a("harmonic", 0.6)
                    .uni("a", 4.0, 0.08)
                    .rvt(4.0, 0.5, 0.8)
                    .hyper(0.3)
                    .delay(0.5, 0.2),
            ),
            (
                "Гул земли",
                pad()
                    .a("sub", 0.0)
                    .b("analog", 0.66, 12.0, 0.25)
                    .f1(Lp24, 700.0, 0.2)
                    .nz(9, 0.05, 0.5)
                    .rvt(3.0, 0.4, 0.8),
            ),
            (
                "Кристаллический",
                pad()
                    .a("digital", 0.3)
                    .f1(Hp12, 600.0, 0.1)
                    .conv(0, 0.35)
                    .rvt(4.0, 0.45, 0.7),
            ),
            (
                "Сэмпл-струна",
                pad()
                    .a("analog", 0.0)
                    .s("a_level", 0.0)
                    .smp(3, 1.0, 0.1)
                    .s("c_key", 1.0)
                    .rvt(0.0, 0.4, 0.6)
                    .dim(0.3),
            ),
            (
                "Широкий синтвейв",
                pad()
                    .a("analog", 0.66)
                    .uni("a", 6.0, 0.18)
                    .f1(Ladder12, 2000.0, 0.2)
                    .chorus(0.4)
                    .rvt(2.0, 0.4, 0.6)
                    .dim(0.4),
            ),
            (
                "Тающий",
                pad()
                    .a("analog", 0.66)
                    .lhz(1, SawDown, 0.07)
                    .mm(1, Lfo1, F1Cut, 0.4)
                    .f1(Lp24, 600.0, 0.3)
                    .rvt(3.0, 0.45, 0.8),
            ),
        ],
    );

    add(
        "Плак",
        vec![
            (
                "Future-плак",
                pluck()
                    .a("analog", 0.66)
                    .uni("a", 5.0, 0.2)
                    .f1(Lp24, 600.0, 0.3)
                    .fenv(0.6, 0.001, 0.25, 0.0, 0.2)
                    .rvt(0.0, 0.25, 0.4)
                    .ott(0.3),
            ),
            (
                "Хаус-плак",
                pluck()
                    .a("analog", 0.66)
                    .f1(Lp24, 400.0, 0.4)
                    .fenv(0.5, 0.001, 0.15, 0.0, 0.1)
                    .delay(0.1875, 0.2),
            ),
            (
                "Колокольчик",
                pluck()
                    .a("analog", 0.0)
                    .b("analog", 0.0, 28.0, 1.0)
                    .s("b_route", 5.0)
                    .warp("a", Fm, 0.3)
                    .env("e2", 0.001, 0.4, 0.0, 0.3)
                    .mm(1, Env2, AWarp, 0.5)
                    .rvt(0.0, 0.3, 0.5),
            ),
            (
                "Калимба",
                pluck()
                    .a("analog", 0.0)
                    .warp("a", SelfPd, 0.4)
                    .env("e2", 0.001, 0.12, 0.0, 0.1)
                    .mm(1, Env2, AWarp, 0.5)
                    .amp(0.001, 0.6, 0.0, 0.4)
                    .conv(4, 0.2),
            ),
            (
                "Струна-гребёнка",
                pluck()
                    .a("analog", 0.66)
                    .nz(0, 0.3, 1.0)
                    .s("noise_route", 0.0)
                    .f1(CombPlus, 440.0, 0.85)
                    .s("f1_key", 1.0)
                    .amp(0.001, 1.2, 0.0, 0.8)
                    .rvt(1.0, 0.2, 0.3),
            ),
            (
                "Синк-щипок",
                pluck()
                    .a("sync", 0.6)
                    .mm(1, Env2, APos, 0.6)
                    .env("e2", 0.001, 0.15, 0.0, 0.1)
                    .rvt(0.0, 0.2, 0.3),
            ),
            (
                "ШИМ-плак",
                pluck()
                    .a("pwm", 0.5)
                    .f1(Lp24, 900.0, 0.3)
                    .fenv(0.45, 0.001, 0.2, 0.0, 0.1)
                    .chorus(0.3),
            ),
            (
                "Маримба",
                pluck()
                    .a("analog", 0.0)
                    .b("analog", 0.0, 12.0, 0.3)
                    .amp(0.001, 0.35, 0.0, 0.25)
                    .f1(Lp12, 3000.0, 0.1)
                    .conv(4, 0.25),
            ),
            (
                "Стеклянный щипок",
                pluck()
                    .a("harmonic", 0.8)
                    .amp(0.001, 0.5, 0.0, 0.4)
                    .f1(Hp12, 500.0, 0.1)
                    .rvt(4.0, 0.3, 0.5),
            ),
            (
                "Пицц-синт",
                pluck()
                    .a("analog", 0.66)
                    .f1(Lp12, 1200.0, 0.1)
                    .fenv(0.3, 0.001, 0.08, 0.0, 0.05)
                    .amp(0.001, 0.15, 0.0, 0.1)
                    .rvt(1.0, 0.2, 0.3),
            ),
            (
                "Кото",
                pluck()
                    .a("analog", 0.66)
                    .warp("a", BendPlus, 0.4)
                    .f1(Bp, 1500.0, 0.4)
                    .amp(0.001, 0.7, 0.0, 0.4)
                    .conv(1, 0.15),
            ),
            (
                "Капля",
                pluck()
                    .a("analog", 0.0)
                    .env("e3", 0.001, 0.06, 0.0, 0.05)
                    .mm(1, Env3, APitch, 0.12)
                    .amp(0.001, 0.25, 0.0, 0.2)
                    .rvt(0.0, 0.25, 0.4),
            ),
            (
                "Деревянный",
                pluck()
                    .a("formant", 0.6)
                    .f1(Bp, 800.0, 0.5)
                    .amp(0.001, 0.2, 0.0, 0.15)
                    .conv(4, 0.3),
            ),
            (
                "Нечётный щипок",
                pluck()
                    .a("analog", 1.0)
                    .warp("a", EvenOdd, 0.7)
                    .f1(Lp24, 1500.0, 0.3)
                    .fenv(0.4, 0.001, 0.2, 0.0, 0.1),
            ),
            (
                "Кислотная капля",
                pluck()
                    .a("sawsq", 0.5)
                    .f1(Acid, 600.0, 0.8)
                    .fenv(0.5, 0.001, 0.12, 0.0, 0.08)
                    .delay(0.125, 0.2),
            ),
            (
                "Октавный плак",
                pluck()
                    .a("analog", 0.66)
                    .stack("a", 1.0)
                    .uni("a", 3.0, 0.1)
                    .f1(Lp24, 800.0, 0.3)
                    .fenv(0.5, 0.001, 0.2, 0.0, 0.15)
                    .rvt(0.0, 0.25, 0.4),
            ),
            (
                "Зерно",
                pluck()
                    .a("analog", 0.0)
                    .s("a_level", 0.2)
                    .grains(1, 0.05, 80.0, 0.04, 0.0)
                    .amp(0.001, 0.4, 0.0, 0.3)
                    .rvt(0.0, 0.25, 0.4),
            ),
            (
                "Металлофон",
                pluck()
                    .a("metal", 0.3)
                    .amp(0.001, 0.9, 0.0, 0.6)
                    .conv(2, 0.2)
                    .rvt(0.0, 0.2, 0.4),
            ),
            (
                "Гуслевой",
                pluck()
                    .a("analog", 0.66)
                    .f1(CombMinus, 330.0, 0.7)
                    .s("f1_key", 1.0)
                    .amp(0.001, 0.9, 0.0, 0.6)
                    .rvt(1.0, 0.2, 0.3),
            ),
            (
                "Резиновый щелчок",
                pluck()
                    .a("analog", 0.66)
                    .warp("a", BendMinus, 0.4)
                    .mm(1, Env2, AWarp, 0.5)
                    .env("e2", 0.001, 0.1, 0.0, 0.05)
                    .f1(Lp24, 2500.0, 0.2),
            ),
            (
                "Пустотелый",
                pluck()
                    .a("formant", 0.2)
                    .f1(Formant, 1000.0, 0.6)
                    .amp(0.001, 0.3, 0.0, 0.2)
                    .delay(0.25, 0.15),
            ),
            (
                "Фазовый",
                pluck()
                    .a("analog", 0.66)
                    .f1(PhaseF, 900.0, 0.6)
                    .fenv(0.3, 0.001, 0.2, 0.0, 0.1)
                    .rvt(0.0, 0.2, 0.3),
            ),
            (
                "Чип-плак",
                pluck()
                    .a("nes", nes(1))
                    .amp(0.001, 0.2, 0.0, 0.1)
                    .delay(0.125, 0.2),
            ),
            (
                "Спектральный щипок",
                pluck()
                    .a("analog", 0.0)
                    .s("a_level", 0.0)
                    .spec(3, 0.0, 0.3, 0.0, 0.0)
                    .amp(0.001, 0.5, 0.0, 0.4)
                    .rvt(0.0, 0.25, 0.4),
            ),
            (
                "Лёгкая пила",
                pluck()
                    .a("analog", 0.66)
                    .f1(Lp12, 2500.0, 0.1)
                    .amp(0.001, 0.3, 0.0, 0.2)
                    .rvt(0.0, 0.15, 0.3),
            ),
            (
                "Гитарный щипок",
                pluck()
                    .a("analog", 0.66)
                    .f1(CombPlus, 196.0, 0.8)
                    .s("f1_key", 1.0)
                    .nz(1, 0.2, 0.8)
                    .s("noise_route", 0.0)
                    .amp(0.001, 1.0, 0.0, 0.5)
                    .conv(3, 0.3),
            ),
            (
                "Синтвейв-плак",
                pluck()
                    .a("analog", 0.66)
                    .b("pwm", 0.4, 0.0, 0.5)
                    .f1(Ladder12, 700.0, 0.3)
                    .fenv(0.5, 0.001, 0.3, 0.0, 0.2)
                    .chorus(0.35)
                    .delay(0.1875, 0.25),
            ),
            (
                "Тональный удар",
                pluck()
                    .a("analog", 0.33)
                    .env("e3", 0.001, 0.1, 0.0, 0.05)
                    .mm(1, Env3, APitch, 0.08)
                    .amp(0.001, 0.35, 0.0, 0.2)
                    .dist(S::Tube, 0.2, 0.0),
            ),
            (
                "Дилей-плак",
                pluck()
                    .a("analog", 0.66)
                    .uni("a", 3.0, 0.1)
                    .f1(Lp24, 1500.0, 0.2)
                    .fenv(0.3, 0.001, 0.15, 0.0, 0.1)
                    .delay(0.1875, 0.35)
                    .s("fx_dl_fb", 0.5),
            ),
            (
                "Пружина",
                pluck()
                    .a("analog", 0.66)
                    .f1(Lp24, 1100.0, 0.3)
                    .fenv(0.4, 0.001, 0.2, 0.0, 0.1)
                    .conv(1, 0.4),
            ),
        ],
    );

    add(
        "Клавиши",
        vec![
            (
                "Электропиано FM",
                keys()
                    .a("analog", 0.0)
                    .b("analog", 0.0, 0.0, 1.0)
                    .s("b_route", 5.0)
                    .warp("a", Fm, 0.2)
                    .env("e2", 0.001, 0.8, 0.1, 0.3)
                    .mm(1, Env2, AWarp, 0.4)
                    .mm(2, Velocity, AWarp, 0.2)
                    .chorus(0.3)
                    .rvt(1.0, 0.2, 0.3),
            ),
            (
                "Орган гармоник",
                keys()
                    .a("harmonic", 0.25)
                    .amp(0.005, 0.1, 1.0, 0.08)
                    .lhz(1, Sine, 6.5)
                    .mb(1, Lfo1, APitch, 0.0015)
                    .rvt(1.0, 0.2, 0.3),
            ),
            (
                "Клавесин",
                keys()
                    .a("pwm", 0.6)
                    .f1(Bp, 2000.0, 0.3)
                    .amp(0.001, 0.5, 0.0, 0.3)
                    .fenv(0.2, 0.001, 0.1, 0.0, 0.1),
            ),
            (
                "Вибрафон",
                keys()
                    .a("analog", 0.0)
                    .b("analog", 0.0, 24.0, 0.3)
                    .lhz(1, Sine, 5.0)
                    .mm(1, Lfo1, Amp, 0.2)
                    .amp(0.001, 1.5, 0.0, 0.8)
                    .rvt(0.0, 0.25, 0.4),
            ),
            (
                "Челеста",
                keys()
                    .a("harmonic", 0.6)
                    .amp(0.001, 0.9, 0.0, 0.5)
                    .f1(Hp12, 600.0, 0.1)
                    .rvt(4.0, 0.25, 0.4),
            ),
            (
                "Уирли",
                keys()
                    .a("analog", 0.33)
                    .warp("a", DistSoft, 0.3)
                    .mm(1, Velocity, AWarp, 0.4)
                    .f1(Lp12, 3000.0, 0.1)
                    .chorus(0.2)
                    .rvt(1.0, 0.2, 0.3),
            ),
            (
                "Игрушечное пианино",
                keys()
                    .a("analog", 1.0)
                    .warp("a", Pwm, 0.5)
                    .amp(0.001, 0.4, 0.0, 0.2)
                    .f1(Lp12, 5000.0, 0.1)
                    .conv(4, 0.3),
            ),
            (
                "Хаус-орган",
                keys()
                    .a("harmonic", 0.4)
                    .warp("a", EvenOdd, 0.4)
                    .amp(0.002, 0.3, 0.6, 0.1)
                    .f1(Lp24, 4000.0, 0.15),
            ),
            (
                "Тёмное пианино",
                keys()
                    .a("analog", 0.33)
                    .b("analog", 0.0, 12.0, 0.4)
                    .f1(Lp24, 1500.0, 0.2)
                    .fenv(0.3, 0.001, 0.6, 0.0, 0.3)
                    .mm(1, Velocity, F1Cut, 0.15)
                    .rvt(0.0, 0.25, 0.5),
            ),
            (
                "Стеклянные клавиши",
                keys()
                    .a("analog", 0.0)
                    .b("analog", 0.0, 31.0, 1.0)
                    .s("b_route", 5.0)
                    .warp("a", Fm, 0.15)
                    .rvt(4.0, 0.3, 0.5)
                    .delay(0.375, 0.15),
            ),
            (
                "Клавинет",
                keys()
                    .a("pwm", 0.8)
                    .f1(Bp, 1200.0, 0.5)
                    .fenv(0.3, 0.001, 0.12, 0.0, 0.08)
                    .amp(0.001, 0.3, 0.2, 0.1)
                    .pha(0.3),
            ),
            (
                "Ретро-синт",
                keys()
                    .a("analog", 0.66)
                    .f1(Ladder12, 1200.0, 0.25)
                    .fenv(0.3, 0.001, 0.5, 0.2, 0.2)
                    .chorus(0.4),
            ),
            (
                "Мягкий FM",
                keys()
                    .a("analog", 0.0)
                    .warp("a", PdOsc, 0.2)
                    .b("analog", 0.0, 12.0, 1.0)
                    .s("b_route", 5.0)
                    .amp(0.003, 1.2, 0.3, 0.4)
                    .rvt(0.0, 0.2, 0.3),
            ),
            (
                "Органчик-перкуссия",
                keys()
                    .a("harmonic", 0.15)
                    .b("harmonic", 0.0, 19.0, 0.4)
                    .env("e3", 0.001, 0.15, 0.0, 0.1)
                    .mm(1, Env3, BLevel, 0.6)
                    .amp(0.002, 0.2, 0.9, 0.08),
            ),
            (
                "Колокола храма",
                keys()
                    .a("metal", 0.5)
                    .amp(0.001, 2.5, 0.0, 1.5)
                    .conv(5, 0.3)
                    .rvt(0.0, 0.3, 0.6),
            ),
            (
                "Плёночные клавиши",
                keys()
                    .a("analog", 0.33)
                    .s("drift", 0.5)
                    .nz(4, 0.04, 0.9)
                    .dist(S::Tape, 0.3, 0.0)
                    .chorus(0.3)
                    .rvt(2.0, 0.25, 0.4),
            ),
            (
                "Музыкальная шкатулка",
                keys()
                    .a("analog", 0.0)
                    .b("analog", 0.0, 24.0, 0.5)
                    .amp(0.001, 0.8, 0.0, 0.5)
                    .f1(Hp12, 800.0, 0.1)
                    .conv(4, 0.35),
            ),
            (
                "Синк-клавиши",
                keys()
                    .a("sync", 0.3)
                    .mm(1, Velocity, APos, 0.4)
                    .f1(Lp24, 3500.0, 0.15)
                    .rvt(0.0, 0.2, 0.3),
            ),
            (
                "Гармошка",
                keys()
                    .a("pwm", 0.2)
                    .uni("a", 2.0, 0.04)
                    .f1(Lp24, 3000.0, 0.1)
                    .amp(0.03, 0.2, 0.9, 0.1),
            ),
            (
                "Пушистые клавиши",
                keys()
                    .a("analog", 0.66)
                    .uni("a", 3.0, 0.08)
                    .f1(Lp12, 1800.0, 0.1)
                    .dim(0.5)
                    .rvt(0.0, 0.25, 0.4),
            ),
            (
                "Лоу-фай пианино",
                keys()
                    .a("analog", 0.33)
                    .b("analog", 0.0, 12.0, 0.3)
                    .dist(S::Bitcrush, 0.3, 0.0)
                    .nz(3, 0.05, 0.8)
                    .f1(Lp12, 2500.0, 0.1)
                    .rvt(1.0, 0.2, 0.3),
            ),
            (
                "Дилей-клавиши",
                keys()
                    .a("harmonic", 0.3)
                    .amp(0.002, 0.8, 0.1, 0.3)
                    .delay(0.1875, 0.3)
                    .s("fx_dl_fb", 0.45)
                    .rvt(0.0, 0.2, 0.3),
            ),
            (
                "Кристальное FM",
                keys()
                    .a("analog", 0.0)
                    .b("analog", 0.0, 36.0, 1.0)
                    .s("b_route", 5.0)
                    .warp("a", Fm, 0.2)
                    .env("e2", 0.001, 0.2, 0.0, 0.1)
                    .mm(1, Env2, AWarp, 0.4)
                    .rvt(4.0, 0.3, 0.5),
            ),
            (
                "Синтвейв-клавиши",
                keys()
                    .a("analog", 0.66)
                    .b("pwm", 0.3, 0.0, 0.5)
                    .f1(Ladder12, 2000.0, 0.2)
                    .chorus(0.4)
                    .rvt(2.0, 0.3, 0.4),
            ),
            (
                "Фэйзер-родес",
                keys()
                    .a("analog", 0.0)
                    .warp("a", DistSoft, 0.2)
                    .mm(1, Velocity, AWarp, 0.5)
                    .pha(0.4)
                    .rvt(1.0, 0.2, 0.3),
            ),
            (
                "Вурлицер-тремоло",
                keys()
                    .a("analog", 0.33)
                    .warp("a", DistTube, 0.25)
                    .lhz(1, Sine, 5.5)
                    .mm(1, Lfo1, Amp, 0.25)
                    .f1(Lp12, 2800.0, 0.1),
            ),
            (
                "Нечётный орган",
                keys()
                    .a("harmonic", 0.3)
                    .warp("a", EvenOdd, 0.8)
                    .amp(0.003, 0.2, 0.9, 0.1)
                    .rvt(1.0, 0.2, 0.3),
            ),
            (
                "Деревянные клавиши",
                keys()
                    .a("formant", 0.5)
                    .f1(Bp, 900.0, 0.4)
                    .amp(0.001, 0.4, 0.0, 0.2)
                    .conv(4, 0.3),
            ),
            (
                "Спектральные клавиши",
                keys()
                    .a("analog", 0.0)
                    .s("a_level", 0.0)
                    .spec(1, 0.0, 0.2, 1.0, 0.4)
                    .amp(0.001, 1.0, 0.1, 0.4)
                    .rvt(0.0, 0.25, 0.4),
            ),
            (
                "Гранд-синт",
                keys()
                    .a("analog", 0.33)
                    .b("harmonic", 0.5, 12.0, 0.25)
                    .f1(Ladder12, 2500.0, 0.15)
                    .fenv(0.25, 0.001, 1.0, 0.1, 0.4)
                    .mm(1, Velocity, F1Cut, 0.2)
                    .rvt(0.0, 0.3, 0.6),
            ),
        ],
    );

    add(
        "Аккорд и стаб",
        vec![
            (
                "Хаус-стаб",
                stab()
                    .a("analog", 0.66)
                    .uni("a", 3.0, 0.1)
                    .f1(Lp24, 900.0, 0.3)
                    .fenv(0.4, 0.001, 0.15, 0.0, 0.1)
                    .rvt(1.0, 0.2, 0.3),
            ),
            (
                "Рейв-гувер",
                stab()
                    .a("pwm", 0.4)
                    .uni("a", 7.0, 0.35)
                    .env("e3", 0.001, 0.2, 0.0, 0.1)
                    .mm(1, Env3, APitch, -0.05)
                    .chorus(0.4)
                    .dist(S::Soft, 0.2, 0.0),
            ),
            (
                "Future-аккорд",
                stab()
                    .a("analog", 0.66)
                    .uni("a", 7.0, 0.25)
                    .f1(Lp24, 1500.0, 0.2)
                    .l(1, SawDown, "1/4")
                    .mm(1, Lfo1, Amp, 0.5)
                    .s("vol", 0.5)
                    .ott(0.35)
                    .rvt(0.0, 0.25, 0.4),
            ),
            (
                "Медный стаб",
                stab()
                    .a("analog", 0.66)
                    .uni("a", 3.0, 0.08)
                    .f1(Lp24, 1200.0, 0.2)
                    .fenv(0.5, 0.02, 0.2, 0.3, 0.1)
                    .amp(0.02, 0.3, 0.5, 0.2),
            ),
            (
                "Органный стаб",
                stab()
                    .a("harmonic", 0.3)
                    .warp("a", EvenOdd, 0.4)
                    .amp(0.002, 0.25, 0.0, 0.15)
                    .rvt(1.0, 0.2, 0.3),
            ),
            (
                "Детюн-аккорд",
                stab()
                    .a("analog", 0.66)
                    .uni("a", 5.0, 0.3)
                    .s("a_blend", 0.8)
                    .f1(Lp24, 2500.0, 0.1)
                    .hyper(0.3)
                    .rvt(0.0, 0.25, 0.4),
            ),
            (
                "Синк-стаб",
                stab()
                    .a("sync", 0.5)
                    .mm(1, Env2, APos, 0.4)
                    .env("e2", 0.001, 0.15, 0.0, 0.1)
                    .dist(S::Hard, 0.2, 0.0),
            ),
            (
                "Гаражный аккорд",
                stab()
                    .a("analog", 0.66)
                    .f1(Lp24, 700.0, 0.35)
                    .fenv(0.35, 0.001, 0.2, 0.0, 0.1)
                    .pha(0.3)
                    .delay(0.1875, 0.2),
            ),
            (
                "Оркестровый удар",
                stab()
                    .a("analog", 0.66)
                    .b("analog", 1.0, -12.0, 0.6)
                    .uni("a", 5.0, 0.15)
                    .nz(1, 0.15, 0.8)
                    .s("noise_route", 0.0)
                    .amp(0.001, 0.5, 0.0, 0.4)
                    .conv(5, 0.3),
            ),
            (
                "Гранжевый",
                stab()
                    .a("analog", 0.66)
                    .dist(S::Stomp, 0.5, 0.0)
                    .f1(Lp24, 2000.0, 0.2)
                    .amp(0.001, 0.4, 0.0, 0.2),
            ),
            (
                "Стеклянный аккорд",
                stab()
                    .a("harmonic", 0.7)
                    .uni("a", 3.0, 0.06)
                    .amp(0.001, 0.5, 0.0, 0.4)
                    .rvt(4.0, 0.3, 0.5),
            ),
            (
                "ШИМ-стаб",
                stab()
                    .a("pwm", 0.5)
                    .lhz(1, Tri, 3.0)
                    .mb(1, Lfo1, APos, 0.2)
                    .f1(Lp24, 1500.0, 0.2),
            ),
            (
                "Кислотный стаб",
                stab()
                    .a("analog", 0.66)
                    .f1(Acid, 800.0, 0.7)
                    .fenv(0.45, 0.001, 0.12, 0.0, 0.08)
                    .dist(S::Tube, 0.25, 0.0),
            ),
            (
                "Вокальный аккорд",
                stab()
                    .a("formant", 0.4)
                    .f1(Formant, 1200.0, 0.6)
                    .amp(0.001, 0.4, 0.6, 0.3)
                    .chorus(0.3)
                    .rvt(0.0, 0.25, 0.4),
            ),
            (
                "FM-стаб",
                stab()
                    .a("analog", 0.0)
                    .b("analog", 0.0, 7.0, 1.0)
                    .s("b_route", 5.0)
                    .warp("a", Fm, 0.4)
                    .env("e2", 0.001, 0.15, 0.0, 0.1)
                    .mm(1, Env2, AWarp, 0.4),
            ),
            (
                "Пульсирующий аккорд",
                stab()
                    .a("analog", 0.66)
                    .uni("a", 5.0, 0.15)
                    .amp(0.002, 1.0, 0.8, 0.3)
                    .l(1, Gate16, "1 bar")
                    .mm(1, Lfo1, Amp, 0.5)
                    .s("vol", 0.5),
            ),
            (
                "Тёмный стаб",
                stab()
                    .a("analog", 0.66)
                    .f1(Lp24, 400.0, 0.4)
                    .fenv(0.3, 0.001, 0.2, 0.0, 0.1)
                    .rvt(3.0, 0.2, 0.5),
            ),
            (
                "Синтвейв-аккорд",
                stab()
                    .a("analog", 0.66)
                    .b("pwm", 0.3, 0.0, 0.5)
                    .f1(Ladder12, 1500.0, 0.25)
                    .chorus(0.4)
                    .amp(0.002, 0.6, 0.3, 0.3)
                    .rvt(2.0, 0.3, 0.4),
            ),
            (
                "Октавный стаб",
                stab()
                    .a("analog", 0.66)
                    .stack("a", 1.0)
                    .uni("a", 3.0, 0.1)
                    .f1(Lp24, 1800.0, 0.2)
                    .fenv(0.3, 0.001, 0.15, 0.0, 0.1),
            ),
            (
                "Металлический стаб",
                stab()
                    .a("metal", 0.4)
                    .conv(2, 0.3)
                    .amp(0.001, 0.3, 0.0, 0.2),
            ),
            (
                "Диско-струнный",
                stab()
                    .a("analog", 0.66)
                    .uni("a", 5.0, 0.12)
                    .f1(Lp24, 3000.0, 0.1)
                    .amp(0.02, 0.3, 0.6, 0.2)
                    .chorus(0.45),
            ),
            (
                "Нечётный стаб",
                stab()
                    .a("analog", 1.0)
                    .warp("a", EvenOdd, 0.6)
                    .f1(Lp24, 1500.0, 0.25)
                    .fenv(0.3, 0.001, 0.15, 0.0, 0.1),
            ),
            (
                "Диффузный стаб",
                stab()
                    .a("analog", 0.66)
                    .f1(Diffuser, 900.0, 0.6)
                    .s("f1_mix", 0.6)
                    .amp(0.001, 0.35, 0.0, 0.25)
                    .rvt(0.0, 0.25, 0.4),
            ),
            (
                "Спектральный аккорд",
                stab()
                    .a("analog", 0.0)
                    .s("a_level", 0.0)
                    .spec(0, 0.4, 0.0, 2.0, 0.3)
                    .amp(0.001, 0.5, 0.2, 0.3),
            ),
            (
                "Лоу-фай стаб",
                stab()
                    .a("analog", 0.66)
                    .dist(S::Bitcrush, 0.35, 0.0)
                    .f1(Lp12, 2000.0, 0.1)
                    .nz(3, 0.05, 0.8),
            ),
            (
                "Деревянный стаб",
                stab().a("formant", 0.6).f1(Bp, 700.0, 0.5).conv(4, 0.3),
            ),
            (
                "Гипер-аккорд",
                stab()
                    .a("analog", 0.66)
                    .uni("a", 7.0, 0.2)
                    .hyper(0.5)
                    .dim(0.3)
                    .f1(Lp24, 2200.0, 0.15)
                    .ott(0.3),
            ),
            (
                "Фазовый аккорд",
                stab()
                    .a("pwm", 0.3)
                    .f1(PhaseF, 800.0, 0.6)
                    .amp(0.002, 0.5, 0.3, 0.3)
                    .pha(0.4),
            ),
            (
                "Кольцевой стаб",
                stab()
                    .a("analog", 0.66)
                    .b("analog", 0.0, 5.0, 0.0)
                    .s("b_route", 5.0)
                    .warp("a", Rm, 0.5)
                    .f1(Lp24, 2500.0, 0.15),
            ),
            (
                "Квадратный стаб",
                stab()
                    .a("analog", 1.0)
                    .uni("a", 3.0, 0.1)
                    .f1(Lp24, 1200.0, 0.3)
                    .fenv(0.4, 0.001, 0.2, 0.0, 0.1)
                    .delay(0.125, 0.2),
            ),
        ],
    );

    add(
        "Арп и секвенция",
        vec![
            (
                "Гейт 1/16",
                arp()
                    .a("analog", 0.66)
                    .uni("a", 5.0, 0.15)
                    .l(1, Gate16, "1 bar")
                    .mm(1, Lfo1, Amp, 0.7)
                    .s("vol", 0.4)
                    .rvt(0.0, 0.2, 0.3),
            ),
            (
                "Ступени фильтра",
                arp()
                    .a("analog", 0.66)
                    .f1(Lp24, 600.0, 0.5)
                    .l(1, Steps, "1/2")
                    .mm(1, Lfo1, F1Cut, 0.35),
            ),
            (
                "S&H-фильтр",
                arp()
                    .a("analog", 0.66)
                    .f1(Lp24, 800.0, 0.5)
                    .l(1, SampleHold, "1/16")
                    .mm(1, Lfo1, F1Cut, 0.35)
                    .delay(0.1875, 0.2),
            ),
            (
                "Чип-арп",
                arp()
                    .a("nes", nes(1))
                    .l(1, Steps, "1/4")
                    .mm(1, Lfo1, APitch, 0.125)
                    .amp(0.001, 0.3, 0.5, 0.1),
            ),
            (
                "Пульс-бас",
                arp()
                    .a("analog", 0.66)
                    .f1(Lp24, 500.0, 0.4)
                    .l(1, Hit, "1/8")
                    .mm(1, Lfo1, F1Cut, 0.4)
                    .sub(0.4, -1.0),
            ),
            (
                "Трансовый арп",
                arp()
                    .a("analog", 0.66)
                    .uni("a", 5.0, 0.2)
                    .f1(Lp24, 1000.0, 0.3)
                    .fenv(0.4, 0.001, 0.12, 0.0, 0.1)
                    .delay(0.1875, 0.3),
            ),
            (
                "Рубленый пэд",
                arp()
                    .a("analog", 0.66)
                    .uni("a", 7.0, 0.2)
                    .amp(0.2, 1.0, 0.9, 0.5)
                    .l(1, Chop, "1 bar")
                    .mm(1, Lfo1, Amp, 0.7)
                    .s("vol", 0.4)
                    .rvt(0.0, 0.3, 0.5),
            ),
            (
                "Гранулярная секвенция",
                arp()
                    .a("analog", 0.0)
                    .s("a_level", 0.0)
                    .grains(3, 0.2, 20.0, 0.08, 0.2)
                    .l(1, Steps, "1/2")
                    .mm(1, Lfo1, CPos, 0.5),
            ),
            (
                "Синк-секвенция",
                arp()
                    .a("sync", 0.2)
                    .l(1, Steps, "1 bar")
                    .mm(1, Lfo1, APos, 0.7)
                    .f1(Lp24, 3000.0, 0.2),
            ),
            (
                "Пинг-понг",
                arp()
                    .a("analog", 0.66)
                    .f1(Lp24, 1500.0, 0.2)
                    .amp(0.001, 0.2, 0.0, 0.1)
                    .delay(0.1875, 0.4)
                    .s("fx_dl_ping", 1.0),
            ),
            (
                "Свинг-гейт",
                arp()
                    .a("pwm", 0.4)
                    .l(1, ChopSwing, "1/2")
                    .mm(1, Lfo1, Amp, 0.6)
                    .s("vol", 0.45),
            ),
            (
                "Риддим-сека",
                arp()
                    .a("sawsq", 0.8)
                    .f1(Formant, 1500.0, 0.6)
                    .l(1, Riddim, "1/4")
                    .mm(1, Lfo1, F1Cut, 0.3)
                    .sub(0.4, -1.0),
            ),
            (
                "Хаос-фильтр",
                arp()
                    .a("analog", 0.66)
                    .f1(Lp24, 900.0, 0.5)
                    .lhz(1, Lorenz, 2.0)
                    .mm(1, Lfo1, F1Cut, 0.4),
            ),
            (
                "Пульсирующая пила",
                arp()
                    .a("analog", 0.66)
                    .l(1, SawDown, "1/8")
                    .mm(1, Lfo1, Amp, 0.6)
                    .s("vol", 0.45)
                    .f1(Lp24, 2500.0, 0.15),
            ),
            (
                "Кислотная линия",
                arp()
                    .mono(0.05)
                    .a("analog", 0.66)
                    .f1(Acid, 400.0, 0.8)
                    .fenv(0.55, 0.001, 0.15, 0.0, 0.08)
                    .l(1, SampleHold, "1/16")
                    .mm(1, Lfo1, F1Cut, 0.15)
                    .dist(S::Tube, 0.3, 0.0),
            ),
            (
                "Пузырьки",
                arp()
                    .a("analog", 0.0)
                    .l(1, SampleHold, "1/16")
                    .mm(1, Lfo1, APitch, 0.12)
                    .amp(0.001, 0.12, 0.0, 0.1)
                    .rvt(0.0, 0.25, 0.4),
            ),
            (
                "Тремоло-аккорды",
                arp()
                    .a("analog", 0.66)
                    .uni("a", 3.0, 0.1)
                    .l(1, Sine, "1/16")
                    .mm(1, Lfo1, Amp, 0.5)
                    .s("vol", 0.5)
                    .amp(0.01, 1.0, 0.9, 0.3),
            ),
            (
                "Формантная сека",
                arp()
                    .a("formant", 0.0)
                    .l(1, Steps, "1 bar")
                    .mm(1, Lfo1, APos, 0.9)
                    .f1(Formant, 1500.0, 0.6),
            ),
            (
                "Пульс-синтвейв",
                arp()
                    .a("analog", 0.66)
                    .b("pwm", 0.3, 0.0, 0.5)
                    .f1(Ladder12, 900.0, 0.3)
                    .fenv(0.4, 0.001, 0.12, 0.0, 0.1)
                    .delay(0.1875, 0.3)
                    .chorus(0.3),
            ),
            (
                "Капель",
                arp()
                    .a("analog", 0.0)
                    .warp("a", SelfPd, 0.5)
                    .amp(0.001, 0.15, 0.0, 0.1)
                    .delay(0.375, 0.35)
                    .rvt(0.0, 0.3, 0.5),
            ),
            (
                "Гейт-шум",
                arp()
                    .a("analog", 0.0)
                    .s("a_level", 0.0)
                    .nz(0, 0.6, 0.7)
                    .s("noise_route", 0.0)
                    .f1(Bp, 2000.0, 0.4)
                    .l(1, Gate16, "1 bar")
                    .mm(1, Lfo1, Amp, 0.8)
                    .s("vol", 0.4),
            ),
            (
                "Октавные прыжки",
                arp()
                    .a("analog", 0.66)
                    .l(1, Square, "1/8")
                    .mb(1, Lfo1, APitch, 0.0625)
                    .f1(Lp24, 2000.0, 0.2),
            ),
            (
                "Резонансная сека",
                arp()
                    .a("pwm", 0.5)
                    .f1(Ladder, 500.0, 0.75)
                    .l(1, Steps, "1/2")
                    .mm(1, Lfo1, F1Cut, 0.3)
                    .dist(S::Soft, 0.2, 0.0),
            ),
            (
                "Вобл-арп",
                arp()
                    .a("analog", 0.66)
                    .f1(Ladder, 600.0, 0.5)
                    .l(1, Wobble, "1/8")
                    .mm(1, Lfo1, F1Cut, 0.4),
            ),
            (
                "Металлический арп",
                arp()
                    .a("metal", 0.3)
                    .amp(0.001, 0.25, 0.0, 0.2)
                    .conv(2, 0.3)
                    .delay(0.1875, 0.25),
            ),
            (
                "Спектральная сека",
                arp()
                    .a("analog", 0.0)
                    .s("a_level", 0.0)
                    .spec(2, 0.0, 0.0, 1.0, 0.5)
                    .l(1, Steps, "1 bar")
                    .mm(1, Lfo1, CPos, 0.8),
            ),
            (
                "Подъёмный арп",
                arp()
                    .a("harmonic", 0.4)
                    .l(1, Rise, "1 bar")
                    .mm(1, Lfo1, F1Cut, 0.4)
                    .f1(Lp24, 400.0, 0.4)
                    .s("l1_mode", 0.0),
            ),
            (
                "Дилей-кристаллы",
                arp()
                    .a("harmonic", 0.7)
                    .amp(0.001, 0.2, 0.0, 0.15)
                    .delay(0.375, 0.4)
                    .s("fx_dl_fb", 0.55)
                    .rvt(4.0, 0.3, 0.5),
            ),
            (
                "Фазовая пульсация",
                arp()
                    .a("analog", 0.66)
                    .uni("a", 4.0, 0.12)
                    .l(1, Tri, "1/4")
                    .pha(0.5)
                    .mm(1, Lfo1, FxPhFreq, 0.5),
            ),
            (
                "Двойной гейт",
                arp()
                    .a("pwm", 0.6)
                    .l(1, Gate16, "1/2")
                    .mm(1, Lfo1, Amp, 0.7)
                    .s("vol", 0.4)
                    .l(2, SampleHold, "1/8")
                    .mm(2, Lfo2, F1Cut, 0.25)
                    .f1(Lp24, 1500.0, 0.3),
            ),
        ],
    );

    add(
        "Атмосфера и FX",
        vec![
            (
                "Райзер шумовой",
                atm()
                    .a("analog", 0.0)
                    .s("a_level", 0.0)
                    .nz(0, 0.7, 0.7)
                    .s("noise_route", 0.0)
                    .f1(Bp, 300.0, 0.4)
                    .l(1, Rise, "4 bars")
                    .s("l1_mode", 2.0)
                    .mm(1, Lfo1, F1Cut, 0.6)
                    .amp(0.01, 1.0, 1.0, 1.0),
            ),
            (
                "Спуск",
                atm()
                    .a("analog", 0.66)
                    .uni("a", 5.0, 0.2)
                    .l(1, SawDown, "2 bars")
                    .s("l1_mode", 2.0)
                    .mm(1, Lfo1, APitch, 0.3)
                    .amp(0.01, 1.0, 1.0, 1.0)
                    .rvt(0.0, 0.3, 0.5),
            ),
            (
                "Удар-бум",
                atm()
                    .a("sub", 0.0)
                    .env("e3", 0.001, 0.4, 0.0, 0.2)
                    .mm(1, Env3, APitch, 0.25)
                    .amp(0.001, 1.5, 0.0, 1.0)
                    .nz(2, 0.3, 0.3)
                    .dist(S::Tube, 0.3, 0.0)
                    .rvt(3.0, 0.35, 0.7),
            ),
            (
                "Ветер в проводах",
                atm()
                    .a("analog", 0.0)
                    .s("a_level", 0.0)
                    .nz(6, 0.6, 0.7)
                    .s("noise_route", 0.0)
                    .f1(CombPlus, 300.0, 0.6)
                    .lhz(1, Smooth, 0.2)
                    .mm(1, Lfo1, F1Cut, 0.2)
                    .rvt(0.0, 0.4, 0.7),
            ),
            (
                "Металлический резонанс",
                atm().a("metal", 0.5).conv(2, 0.5).rvt(3.0, 0.4, 0.8),
            ),
            (
                "Лазерный выстрел",
                atm()
                    .a("sync", 0.6)
                    .amp(0.001, 0.3, 0.0, 0.2)
                    .env("e3", 0.001, 0.25, 0.0, 0.1)
                    .mm(1, Env3, APitch, 0.4)
                    .delay(0.1875, 0.3),
            ),
            (
                "Сирена",
                atm()
                    .a("analog", 0.66)
                    .lhz(1, Tri, 0.5)
                    .mb(1, Lfo1, APitch, 0.05)
                    .amp(0.05, 1.0, 1.0, 0.5)
                    .rvt(0.0, 0.3, 0.5),
            ),
            (
                "Гранулярный дождь",
                atm()
                    .a("analog", 0.0)
                    .s("a_level", 0.0)
                    .grains(5, 0.3, 100.0, 0.05, 0.05)
                    .s("c_rpos", 0.5)
                    .s("c_rpan", 1.0)
                    .rvt(0.0, 0.3, 0.5),
            ),
            (
                "Спектральная заморозка",
                atm()
                    .a("analog", 0.0)
                    .s("a_level", 0.0)
                    .spec(0, 0.6, 0.0, 3.0, 0.8)
                    .rvt(3.0, 0.45, 0.9),
            ),
            (
                "Подводный дрон",
                atm()
                    .a("analog", 0.33)
                    .b("analog", 0.33, 7.0, 0.4)
                    .f1(Lp24, 400.0, 0.3)
                    .lhz(1, Sine, 0.07)
                    .mm(1, Lfo1, F1Cut, 0.15)
                    .rvt(3.0, 0.45, 0.9),
            ),
            (
                "Радиопомехи",
                atm()
                    .a("analog", 0.0)
                    .s("a_level", 0.0)
                    .nz(7, 0.5, 1.0)
                    .s("noise_route", 0.0)
                    .f1(Bp, 1500.0, 0.6)
                    .l(1, SampleHold, "1/16")
                    .mm(1, Lfo1, F1Cut, 0.4),
            ),
            (
                "Гейгер",
                atm()
                    .a("analog", 0.0)
                    .s("a_level", 0.0)
                    .nz(8, 0.7, 1.0)
                    .s("noise_route", 4.0)
                    .rvt(1.0, 0.2, 0.3),
            ),
            (
                "Тёмный гул",
                atm()
                    .a("sub", 0.0)
                    .nz(9, 0.3, 0.6)
                    .s("noise_route", 0.0)
                    .f1(Lp24, 300.0, 0.3)
                    .rvt(3.0, 0.4, 0.8),
            ),
            (
                "Взлёт",
                atm()
                    .a("analog", 0.66)
                    .uni("a", 7.0, 0.3)
                    .l(1, Rise, "2 bars")
                    .s("l1_mode", 2.0)
                    .mm(1, Lfo1, APitch, 0.15)
                    .mm(2, Lfo1, F1Cut, 0.5)
                    .f1(Lp24, 300.0, 0.3)
                    .amp(0.01, 1.0, 1.0, 1.0),
            ),
            (
                "Космическая пыль",
                atm()
                    .a("harmonic", 0.9)
                    .grains(4, 0.5, 30.0, 0.2, 0.02)
                    .rvt(4.0, 0.5, 0.9),
            ),
            (
                "Хаос-текстура",
                atm()
                    .a("tear", 0.5)
                    .lhz(1, Rossler, 0.3)
                    .mm(1, Lfo1, APos, 0.6)
                    .f1(Diffuser, 1000.0, 0.6)
                    .rvt(0.0, 0.4, 0.7),
            ),
            (
                "Пружинное эхо",
                atm()
                    .a("analog", 0.0)
                    .amp(0.001, 0.2, 0.0, 0.2)
                    .conv(1, 0.6)
                    .delay(0.375, 0.3),
            ),
            (
                "Виниловая ночь",
                atm()
                    .a("analog", 0.33)
                    .s("a_level", 0.4)
                    .nz(3, 0.3, 0.8)
                    .s("noise_route", 4.0)
                    .dist(S::Tape, 0.2, 0.0)
                    .rvt(2.0, 0.3, 0.6),
            ),
            (
                "Свип-фильтр",
                atm()
                    .a("analog", 0.66)
                    .uni("a", 5.0, 0.2)
                    .f1(Lp24, 200.0, 0.6)
                    .lhz(1, Sine, 0.05)
                    .mm(1, Lfo1, F1Cut, 0.6)
                    .rvt(0.0, 0.35, 0.6),
            ),
            (
                "Кольцевой звон",
                atm()
                    .a("analog", 0.0)
                    .b("analog", 0.0, 13.0, 0.0)
                    .s("b_route", 5.0)
                    .warp("a", Rm, 0.8)
                    .amp(0.001, 2.0, 0.0, 1.5)
                    .rvt(0.0, 0.4, 0.7),
            ),
            (
                "Глитч",
                atm()
                    .a("digital", 0.5)
                    .l(1, SampleHold, "1/32")
                    .mm(1, Lfo1, APos, 0.8)
                    .mm(2, Lfo1, APitch, 0.1)
                    .dist(S::Bitcrush, 0.4, 0.0)
                    .amp(0.001, 0.5, 0.5, 0.2),
            ),
            (
                "Хор призраков",
                atm()
                    .a("formant", 0.3)
                    .lhz(1, Smooth, 0.1)
                    .mm(1, Lfo1, APos, 0.7)
                    .f1(Formant, 1200.0, 0.6)
                    .rvt(3.0, 0.5, 0.9)
                    .dim(0.4),
            ),
            (
                "Рокот",
                atm()
                    .a("analog", 0.66)
                    .b("analog", 0.66, -12.0, 0.8)
                    .f1(Lp24, 250.0, 0.4)
                    .lhz(1, SampleHold, 8.0)
                    .mm(1, Lfo1, F1Cut, 0.15)
                    .dist(S::Dirty, 0.3, 0.0),
            ),
            (
                "Стеклянный ветер",
                atm()
                    .a("analog", 0.0)
                    .s("a_level", 0.0)
                    .nz(6, 0.5, 1.0)
                    .s("noise_route", 0.0)
                    .f1(Hp12, 2000.0, 0.3)
                    .conv(0, 0.4)
                    .rvt(4.0, 0.4, 0.8),
            ),
            (
                "Импульс-удар",
                atm()
                    .a("analog", 0.0)
                    .nz(0, 0.6, 0.9)
                    .s("noise_route", 3.0)
                    .amp(0.001, 0.4, 0.0, 0.3)
                    .conv(5, 0.6),
            ),
            (
                "Пульсирующий дрон",
                atm()
                    .a("analog", 0.66)
                    .uni("a", 5.0, 0.15)
                    .l(1, Sine, "1/2")
                    .mm(1, Lfo1, Amp, 0.5)
                    .s("vol", 0.5)
                    .f1(Lp24, 800.0, 0.3)
                    .rvt(3.0, 0.4, 0.8),
            ),
            (
                "Тающий лёд",
                atm()
                    .a("harmonic", 0.6)
                    .spec(4, 0.2, 0.02, 3.0, 0.6)
                    .rvt(4.0, 0.5, 0.9),
            ),
            (
                "Фазовый вихрь",
                atm()
                    .a("analog", 0.66)
                    .uni("a", 7.0, 0.25)
                    .pha(0.8)
                    .lhz(1, Sine, 0.1)
                    .mm(1, Lfo1, FxPhFreq, 0.5)
                    .rvt(0.0, 0.4, 0.7),
            ),
            (
                "Дождь за окном",
                atm()
                    .a("analog", 0.0)
                    .s("a_level", 0.0)
                    .nz(5, 0.6, 0.9)
                    .s("noise_route", 0.0)
                    .f1(Lp12, 3500.0, 0.1)
                    .rvt(0.0, 0.3, 0.5),
            ),
            (
                "Финальный спуск",
                atm()
                    .a("sub", 0.0)
                    .b("analog", 0.66, 0.0, 0.5)
                    .l(1, SawDown, "1 bar")
                    .s("l1_mode", 2.0)
                    .mm(1, Lfo1, APitch, 0.25)
                    .mm(2, Lfo1, BPitch, 0.25)
                    .amp(0.001, 1.0, 1.0, 0.5)
                    .rvt(3.0, 0.4, 0.8),
            ),
        ],
    );
    out
}
