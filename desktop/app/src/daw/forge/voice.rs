
use std::sync::Arc;

use super::drive::Drive;
use super::filter::Filter;
use super::mods::{Dest, Env, FX_DESTS, FX_FIRST, LFOS, Lfo, MACROS, SOURCES, Source, route};
use super::os::Halfband;
use super::osc::Osc;
use super::patch::linked::{Bank, Layer, Player};
use super::patch::{Patch, Route};
use super::table;

pub const MAX_VOICES: usize = 32;

const CUT_OCT: f32 = 9.966;
const SEMIS: f32 = 96.0;
const RATE_OCT: f32 = 11.97;

#[derive(Clone, Copy)]
struct Pow2 {
    x: f32,
    y: f32,
}

impl Default for Pow2 {
    fn default() -> Self {
        Pow2 { x: 0.0, y: 1.0 }
    }
}

impl Pow2 {
    #[inline]
    fn of(&mut self, x: f32) -> f32 {
        if x != self.x {
            self.x = x;
            self.y = x.exp2();
        }
        self.y
    }
}

pub struct Voice {
    pub key: u8,
    vel: f32,
    pub age: u64,
    pub gate: bool,
    pitch: f32, // Current pitch in semitones including glide
    target: f32,
    osc: [Osc; 3],
    players: [Option<Player>; 3],
    impact: super::patch::impact::State,
    sub_phase: f32,
    noise: u32,
    noise_lp: f32,
    noise_pos: f32,
    gran: super::grain::Granulator,
    multi: super::multi::Player,
    spec: super::spectral::Voice,
    spec_last: f32,
    filt: [[Filter; 2]; 2],
    drive: [Drive; 2],
    env: [crate::daw::forge::mods::Env; 4],
    lfo: [Lfo; LFOS],
    lfo_last: [f32; LFOS],
    pw: [Pow2; 14],
    rnd: f32,
    fx_m: [f32; FX_DESTS],
    env_m: [f32; 6],
    mac_m: [f32; MACROS],
    live_pos: [f32; 2],
    live_warp: [f32; 2],
    down: [Halfband; 2],
    down_d: Halfband,
    down_b: [Halfband; 2],
    pub bus2: (f32, f32),
    down_c: [Halfband; 2],
    bus3: (f32, f32),
    last_a: f32,
    drift: f32,
    drift_to: f32,
    drift_t: f32,
    x: crate::daw::model::NoteX,
    slide: bool,
}

impl Voice {
    fn new(seed: u32) -> Self {
        Self {
            key: 0,
            vel: 0.0,
            age: 0,
            gate: false,
            pitch: 60.0,
            target: 60.0,
            osc: [
                Osc::new(table::get("analog"), seed),
                Osc::new(table::get("analog"), seed.wrapping_mul(7919)),
                Osc::new(table::get("analog"), seed ^ 0x86b1),
            ],
            players: [None, None, None],
            impact: Default::default(),
            sub_phase: 0.0,
            noise: seed | 1,
            noise_lp: 0.0,
            noise_pos: 0.0,
            gran: super::grain::Granulator::new(seed ^ 0x5bd1_e995),
            multi: super::multi::Player::default(),
            spec: super::spectral::Voice::default(),
            spec_last: 0.0,
            filt: Default::default(),
            drive: Default::default(),
            env: [Env::default(); 4],
            lfo: [Lfo::default(); LFOS],
            lfo_last: [0.0; LFOS],
            pw: [Pow2::default(); 14],
            rnd: 0.0,
            fx_m: [0.0; FX_DESTS],
            env_m: [0.0; 6],
            mac_m: [0.0; MACROS],
            live_pos: [0.0; 2],
            live_warp: [0.0; 2],
            down: Default::default(),
            down_d: Halfband::default(),
            down_b: Default::default(),
            down_c: Default::default(),
            bus3: (0., 0.),
            bus2: (0.0, 0.0),
            last_a: 0.0,
            drift: 0.0,
            drift_to: 0.0,
            drift_t: 0.0,
            x: crate::daw::model::NoteX::default(),
            slide: false,
        }
    }

    fn apply_x(&mut self, x: &crate::daw::model::NoteX, from: Option<f32>) {
        let f = x.fine / 100.0;
        if (self.pitch - self.target).abs() < 1e-6 {
            self.pitch += f;
        }
        self.target += f;
        self.slide = false;
        if x.slide
            && let Some(from) = from
        {
            self.pitch = from;
            self.slide = true;
        }
        self.x = *x;
    }

    pub fn active(&self) -> bool {
        !self.env[0].done()
    }

    fn start(
        &mut self,
        p: &Patch,
        (key, vel): (u8, u8),
        age: u64,
        glide_from: Option<f32>,
        retrig: bool,
        (now, bpm): (f64, f32),
    ) {
        self.key = key;
        self.vel = vel as f32 / 127.0;
        self.age = age;
        self.gate = true;
        self.target = key as f32;
        self.pitch = glide_from.unwrap_or(key as f32);
        if retrig {
            self.impact.reset();
            for i in 0..3 {
                match p.layer(i) {
                    Some(Layer::Wave(w)) => self.osc[i].table = w.clone(),
                    Some(layer) => {
                        if let Some(player) = &mut self.players[i] {
                            player.start(layer, key, vel);
                        }
                    }
                    None => self.osc[i].table = table::get(&p.table[i]),
                }
                self.osc[i].retrigger(&p.osc[i]);
            }
            for e in &mut self.env {
                e.gate();
            }
            let seed = (key as u32).wrapping_mul(2654435761) ^ age as u32;
            for (i, l) in self.lfo.iter_mut().enumerate() {
                l.retrigger(&p.lfo[i], seed.wrapping_add(i as u32), now, bpm);
            }
            self.rnd = (seed >> 8) as f32 / (u32::MAX >> 8) as f32;
            self.noise_pos = self.rnd * 100_000.0;
            self.gran.retrigger();
            if let Some(m) = &p.multi {
                self.multi.start(m, key, vel);
            }
            if p.spectral.is_some() {
                self.spec.start();
            }
            if !self.active() {
                for f in self.filt.iter_mut().flatten() {
                    f.reset();
                }
            }
        }
    }

    fn release(&mut self) {
        self.gate = false;
        for e in &mut self.env {
            e.release();
        }
    }

    #[inline]
    fn white(&mut self) -> f32 {
        self.noise ^= self.noise << 13;
        self.noise ^= self.noise >> 17;
        self.noise ^= self.noise << 5;
        self.noise as f32 / u32::MAX as f32 * 2.0 - 1.0
    }

    #[inline]
    fn tick(&mut self, p: &Patch, sr: f32, bpm: f32) -> (f32, f32, f32) {
        let dt = 1.0 / sr;
        let em = self.env_m;
        if em.iter().any(|x| *x != 0.0) {
            let t = |v: f32, m: f32| (v * (m * 14.3).exp2()).clamp(0.0005, 15.0);
            let mut e1 = p.env[0];
            e1.attack = t(e1.attack, em[0]);
            e1.decay = t(e1.decay, em[1]);
            e1.sustain = (e1.sustain + em[2]).clamp(0.0, 1.0);
            e1.release = t(e1.release, em[3]);
            let mut e2 = p.env[1];
            e2.attack = t(e2.attack, em[4]);
            e2.decay = t(e2.decay, em[5]);
            self.env[0].tick(&e1, dt);
            self.env[1].tick(&e2, dt);
        } else {
            self.env[0].tick(&p.env[0], dt);
            self.env[1].tick(&p.env[1], dt);
        }
        for i in 2..4 {
            self.env[i].tick(&p.env[i], dt);
        }
        let mut src = [0.0f32; SOURCES];
        src[Source::Env2 as usize] = self.env[1].value();
        src[Source::Env3 as usize] = self.env[2].value();
        src[Source::Env4 as usize] = self.env[3].value();
        src[Source::AmpEnv as usize] = self.env[0].value();
        src[Source::Wheel as usize] = p.wheel;
        src[Source::Velocity as usize] = self.vel;
        src[Source::Note as usize] = self.key as f32 / 127.0;
        src[Source::Random as usize] = self.rnd;
        for i in 0..MACROS {
            src[Source::Macro1 as usize + i] = (p.macros[i] + self.mac_m[i]).clamp(0.0, 1.0);
        }
        let rough = if !p.points.is_empty()
            || p.slots.iter().any(|s| {
                (Dest::Lfo1Rate as usize..=Dest::Lfo8Rate as usize).contains(&(s.dest as usize))
            }) {
            for i in 0..LFOS {
                src[Source::Lfo1 as usize + i] = self.lfo_last[i];
            }
            route(&p.slots, &src)
        } else {
            [0.0; super::mods::DESTS]
        };
        for i in 0..LFOS {
            let d = if i < 4 {
                Dest::Lfo1Rate as usize + i
            } else {
                Dest::Lfo5Rate as usize + i - 4
            };
            let rate = self.pw[6 + i].of(rough[d] * RATE_OCT);
            let v = if p.points.iter().any(|(l, _, _)| *l == i) {
                let mut shape = p.lfo[i];
                for &(l, point, dst) in &p.points {
                    if l == i {
                        let y = &mut shape.curve.pts[point].1;
                        *y = (*y + rough[dst]).clamp(0., 1.);
                    }
                }
                self.lfo[i].tick(&shape, dt, bpm, rate)
            } else {
                self.lfo[i].tick(&p.lfo[i], dt, bpm, rate)
            };
            self.lfo_last[i] = v;
            src[Source::Lfo1 as usize + i] = v;
        }
        let m = route(&p.slots, &src);
        self.fx_m.copy_from_slice(&m[FX_FIRST..FX_FIRST + FX_DESTS]);
        self.env_m
            .copy_from_slice(&m[Dest::E1Att as usize..=Dest::E2Dec as usize]);
        self.mac_m
            .copy_from_slice(&m[Dest::Mac1 as usize..=Dest::Mac8 as usize]);
        let glide = if self.slide && p.glide <= 0.0005 {
            0.06
        } else {
            p.glide
        };
        if glide > 0.0005 {
            let k = 1.0 - (-dt / (glide * 0.4)).exp();
            self.pitch += (self.target - self.pitch) * k;
        } else {
            self.pitch = self.target;
        }
        let sr2 = sr * 2.0;
        let mut drift = 0.0;
        if p.drift > 0.0 {
            self.drift_t += dt;
            if self.drift_t > 0.7 {
                self.drift_t = 0.0;
                self.drift_to = self.white();
            }
            self.drift += (self.drift_to - self.drift) * (dt / 0.5).min(1.0);
            drift = self.drift * p.drift * 0.12;
        }
        let tuned = self.pitch + (p.tune + 24.0 * m[Dest::Tuning as usize]).clamp(-12.0, 12.0);
        let pitch_a = tuned + drift + m[Dest::APitch as usize] * SEMIS;
        let pitch_b = tuned - drift * 0.7 + m[Dest::BPitch as usize] * SEMIS;
        let pos_a = (p.osc[0].pos + m[Dest::APos as usize]).clamp(0.0, 1.0);
        let pos_b = (p.osc[1].pos + m[Dest::BPos as usize]).clamp(0.0, 1.0);
        let warp_a = (p.osc[0].warp_amt + m[Dest::AWarp as usize]).clamp(0.0, 1.0);
        let warp_b = (p.osc[1].warp_amt + m[Dest::BWarp as usize]).clamp(0.0, 1.0);
        self.live_pos = [pos_a, pos_b];
        self.live_warp = [warp_a, warp_b];
        let mut pa = p.osc[0];
        pa.level = (pa.level + m[Dest::ALevel as usize]).clamp(0.0, 1.5);
        pa.detune = (pa.detune + m[Dest::ADetune as usize]).clamp(0.0, 1.0);
        pa.blend = (pa.blend + m[Dest::ABlend as usize]).clamp(0.0, 1.0);
        pa.pan = (pa.pan + 2.0 * m[Dest::APan as usize]).clamp(-1.0, 1.0);
        pa.warp2_amt = (pa.warp2_amt + m[Dest::AWarp2 as usize]).clamp(0.0, 1.0);
        let mut pb = p.osc[1];
        pb.level = (pb.level + m[Dest::BLevel as usize]).clamp(0.0, 1.5);
        pb.detune = (pb.detune + m[Dest::BDetune as usize]).clamp(0.0, 1.0);
        pb.blend = (pb.blend + m[Dest::BBlend as usize]).clamp(0.0, 1.0);
        pb.pan = (pb.pan + 2.0 * m[Dest::BPan as usize]).clamp(-1.0, 1.0);
        pb.warp2_amt = (pb.warp2_amt + m[Dest::BWarp2 as usize]).clamp(0.0, 1.0);
        let sub_level = (p.sub_level + m[Dest::SubLevel as usize]).clamp(0.0, 1.5);
        let noise_level = (p.noise_level + m[Dest::NoiseLevel as usize]).clamp(0.0, 1.5);
        let env2 = self.env[1].value();
        let pitch_now = tuned;
        let x_oct = (self.x.cut - 0.5) * 8.0;
        let x_res = self.x.res - 0.5;
        let cut = |i: usize, dm: usize, pw: &mut Pow2| {
            let f = &p.filt[i];
            let oct =
                f.env * env2 * 8.0 + m[dm] * CUT_OCT + x_oct + f.key * (pitch_now - 60.0) / 12.0;
            (f.cut * pw.of(oct)).clamp(16.0, 40000.0)
        };
        let c1 = cut(0, Dest::F1Cut as usize, &mut self.pw[3]);
        let c2 = cut(1, Dest::F2Cut as usize, &mut self.pw[4]);
        let r1 = (p.filt[0].res + m[Dest::F1Res as usize] + x_res).clamp(0.0, 1.0);
        let r2 = (p.filt[1].res + m[Dest::F2Res as usize] + x_res).clamp(0.0, 1.0);
        let d1 = (p.filt[0].drive + m[Dest::F1Drive as usize]).clamp(0.0, 1.0);
        let d2 = (p.filt[1].drive + m[Dest::F2Drive as usize]).clamp(0.0, 1.0);
        let mix1 = (p.filt[0].mix + m[Dest::F1Mix as usize]).clamp(0.0, 1.0);
        let mix2 = (p.filt[1].mix + m[Dest::F2Mix as usize]).clamp(0.0, 1.0);
        let vol_k = if m[Dest::Amp as usize] != 0.0 {
            ((p.vol + 1.5 * m[Dest::Amp as usize]).max(0.0) / p.vol.max(1e-3)).min(8.0)
        } else {
            1.0
        };
        let amp = self.env[0].value() * (1.0 - p.vel + p.vel * self.vel) * vol_k;
        let pan = (m[Dest::Pan as usize] + self.x.pan).clamp(-1.0, 1.0);
        let fa = 440.0 * self.pw[0].of((pitch_a - 69.0) / 12.0);
        let fb = 440.0 * self.pw[1].of((pitch_b - 69.0) / 12.0);
        let fsub = 440.0 * self.pw[2].of((tuned + 12.0 * p.sub_oct as f32 - 69.0) / 12.0);
        let mut outs = [(0.0f32, 0.0f32); 2];
        let mut direct = [0.0f32; 2];
        let mut b3 = [(0.0f32, 0.0f32); 2];
        let mut b2 = [(0.0f32, 0.0f32); 2];
        for (k, out) in outs.iter_mut().enumerate() {
            self.sub_phase = (self.sub_phase + fsub / sr2).fract();
            let x = self.sub_phase;
            let sub_wave = match p.sub_shape {
                1 => 1.0 - 4.0 * (x - 0.5).abs(),
                2 => {
                    if x < 0.5 {
                        0.8
                    } else {
                        -0.8
                    }
                }
                _ => (x * std::f32::consts::TAU).sin(),
            };
            let sub = if p.sub_on { sub_level * sub_wave } else { 0.0 };
            let (bl, br) = if p.osc[1].on {
                if let (Some(player), Some(layer)) = (&mut self.players[1], p.layer(1)) {
                    player.tick(layer, &pb, (pitch_b, pos_b), sr2, self.gate, k == 0)
                } else {
                    self.osc[1].tick_with(&pb, fb, sr2, pos_b, warp_b, (self.last_a, sub_wave))
                }
            } else {
                (0.0, 0.0)
            };
            let bmono = 0.5 * (bl + br);
            let (al, ar) = if p.osc[0].on {
                if let (Some(player), Some(layer)) = (&mut self.players[0], p.layer(0)) {
                    player.tick(layer, &pa, (pitch_a, pos_a), sr2, self.gate, k == 0)
                } else {
                    self.osc[0].tick_with(&pa, fa, sr2, pos_a, warp_a, (bmono, sub_wave))
                }
            } else {
                (0.0, 0.0)
            };
            self.last_a = 0.5 * (al + ar);
            let mut noise = 0.0;
            if p.noise_on {
                let w = match &p.noise_buf {
                    Some(buf) if !buf.is_empty() => {
                        let rate = super::noise::SR / sr2
                            * if p.noise_key {
                                self.pw[5].of((tuned - 60.0) / 12.0)
                            } else {
                                1.0
                            };
                        let n = buf.len() as f32;
                        self.noise_pos = (self.noise_pos + rate).rem_euclid(n);
                        let a = self.noise_pos as usize % buf.len();
                        let b = (a + 1) % buf.len();
                        buf[a] + (buf[b] - buf[a]) * self.noise_pos.fract()
                    }
                    _ => self.white(),
                };
                let k = 0.02 + 0.98 * p.noise_color;
                self.noise_lp += (w - self.noise_lp) * k;
                noise = self.noise_lp * noise_level;
            }
            let mut bus = [(0.0f32, 0.0f32); 5]; // F1, F2, bypass, direct, bus 2
            let mut put = |r: Route, l: f32, rr: f32| match r {
                Route::F1 => {
                    bus[0].0 += l;
                    bus[0].1 += rr;
                }
                Route::F2 => {
                    bus[1].0 += l;
                    bus[1].1 += rr;
                }
                Route::Both => {
                    bus[0].0 += l;
                    bus[0].1 += rr;
                    bus[1].0 += l;
                    bus[1].1 += rr;
                }
                Route::Bypass => {
                    bus[2].0 += l;
                    bus[2].1 += rr;
                }
                Route::Direct => {
                    bus[3].0 += l;
                    bus[3].1 += rr;
                }
                Route::Bus2 => {
                    bus[4].0 += l;
                    bus[4].1 += rr;
                }
                Route::Silent => {}
            };
            put(p.route[1], bl, br);
            put(p.route[0], al, ar);
            put(p.sub_route, sub, sub);
            put(p.noise_route, noise, noise);
            let cross = (p.cross + m[Dest::CCross as usize]).clamp(0.0, 1.0);
            let mut c_sample = (0., 0.);
            let mut layer_c = |l: f32, r: f32| {
                if cross > 0.0 {
                    let ring = |a: f32| 1.0 + cross * ((2.0 * a).clamp(-1.5, 1.5) - 1.0);
                    c_sample = (l * ring(al), r * ring(ar));
                } else {
                    c_sample = (l, r);
                }
            };
            if p.gran.on && (p.gran.mode == 6 || p.layer(2).is_some()) {
                let mut pc = p.osc[2];
                pc.warp_amt = (pc.warp_amt + m[Dest::CWarp as usize]).clamp(0.0, 1.0);
                pc.pan = (pc.pan + 2.0 * m[Dest::CPan as usize]).clamp(-1.0, 1.0);
                pc.level = (pc.level + m[Dest::CLevel as usize]).clamp(0.0, 1.5);
                let pitch = tuned + m[Dest::CPitch as usize] * SEMIS;
                let pos = (pc.pos + m[Dest::CPos as usize]).clamp(0.0, 1.0);
                let (l, r) = if let (Some(player), Some(layer)) = (&mut self.players[2], p.layer(2))
                {
                    player.tick(layer, &pc, (pitch, pos), sr2, self.gate, k == 0)
                } else {
                    let hz = 440.0 * 2f32.powf((pitch - 69.0) / 12.0);
                    self.osc[2].tick_with(&pc, hz, sr2, pos, pc.warp_amt, (self.last_a, sub_wave))
                };
                layer_c(l, r);
            } else if let (true, 5, Some(sp)) = (p.gran.on, p.gran.mode, &p.spectral) {
                if k == 0 {
                    let sprm = super::spectral::Params {
                        pos: (p.gran.pos + m[Dest::CPos as usize]).clamp(0.0, 1.0),
                        scan: p.gran.scan,
                        semi: p.gran.semi + m[Dest::CPitch as usize] * 96.0,
                        warp: p.spec_warp.0,
                        amt: p.spec_warp.1,
                    };
                    let key = if p.gran.keytrack { tuned } else { 60.0 };
                    self.spec_last = self.spec.tick(sp, &sprm, key);
                }
                let level = (p.gran.level + m[Dest::CLevel as usize]).clamp(0.0, 1.5);
                let v = self.spec_last * level;
                let a = ((p.gran.pan + 2.0 * m[Dest::CPan as usize]).clamp(-1.0, 1.0) + 1.0)
                    * std::f32::consts::FRAC_PI_4;
                layer_c(
                    v * a.cos() * std::f32::consts::SQRT_2,
                    v * a.sin() * std::f32::consts::SQRT_2,
                );
            } else if let (true, 4, Some(_)) = (p.gran.on, p.gran.mode, &p.multi) {
                let level = (p.gran.level + m[Dest::CLevel as usize]).clamp(0.0, 1.5);
                let pitch = tuned + p.gran.semi + m[Dest::CPitch as usize] * 96.0;
                let v = self.multi.tick(pitch, sr2, self.gate) * level;
                let a = ((p.gran.pan + 2.0 * m[Dest::CPan as usize]).clamp(-1.0, 1.0) + 1.0)
                    * std::f32::consts::FRAC_PI_4;
                layer_c(
                    v * a.cos() * std::f32::consts::SQRT_2,
                    v * a.sin() * std::f32::consts::SQRT_2,
                );
            } else if let (true, Some(buf)) = (p.gran.on, &p.gran_buf) {
                let mut gp = p.gran;
                gp.pan = (gp.pan + 2.0 * m[Dest::CPan as usize]).clamp(-1.0, 1.0);
                gp.level = (gp.level + m[Dest::CLevel as usize]).clamp(0.0, 1.5);
                let (gl, gr) = self.gran.tick(
                    buf,
                    &gp,
                    tuned,
                    sr2,
                    super::noise::SR,
                    m[Dest::CPos as usize],
                    m[Dest::CDensity as usize],
                    m[Dest::CLen as usize],
                    m[Dest::CPitch as usize],
                );
                layer_c(gl, gr);
            }
            put(p.gran_route, c_sample.0, c_sample.1);
            let run = |filt: &mut [Filter; 2],
                       fp: &crate::daw::forge::patch::FilterParams,
                       x: (f32, f32),
                       c: f32,
                       r: f32,
                       d: f32,
                       mix: f32|
             -> (f32, f32) {
                if !fp.on {
                    return x;
                }
                let yl = filt[0].tick(fp.kind, x.0, c, r, d, sr2);
                let yr = filt[1].tick(fp.kind, x.1, c, r, d, sr2);
                (x.0 + (yl - x.0) * mix, x.1 + (yr - x.1) * mix)
            };
            let (f1l, f1r) = run(&mut self.filt[0], &p.filt[0], bus[0], c1, r1, d1, mix1);
            let input2 = if p.serial {
                (f1l + bus[1].0, f1r + bus[1].1)
            } else {
                bus[1]
            };
            let f2 = run(&mut self.filt[1], &p.filt[1], input2, c2, r2, d2, mix2);
            let (mut l, mut r) = if p.serial {
                f2
            } else {
                (f1l + f2.0, f1r + f2.1)
            };
            if p.send_active != [false; 2] {
                let taps = [
                    (al, ar),
                    (bl, br),
                    c_sample,
                    (noise, noise),
                    (sub, sub),
                    (f1l, f1r),
                    f2,
                ];
                for (j, target) in [&mut bus[4], &mut b3[k]].into_iter().enumerate() {
                    if !p.send_active[j] {
                        continue;
                    }
                    for (i, &(x, y)) in taps.iter().enumerate() {
                        let a = (p.sends[j][i] + m[Dest::Send1From0 as usize + 7 * j + i])
                            .clamp(0., 1.);
                        target.0 += a * x;
                        target.1 += a * y;
                    }
                }
            }
            l += bus[2].0;
            r += bus[2].1;
            if let Some(dp) = &p.vdrive {
                let mut dp = *dp;
                dp.drive = (dp.drive + m[Dest::VDrive as usize]).clamp(0.0, 1.0);
                l = self.drive[0].tick(&dp, l, sr2);
                r = self.drive[1].tick(&dp, r, sr2);
            }
            if p.impact.model != 0 && p.impact.blend > 0. {
                let (a, b) = self
                    .impact
                    .tick(&p.impact, fa, sr2, bpm, self.vel, 0.5 * (l + r));
                l += (a - l) * p.impact.blend;
                r += (b - r) * p.impact.blend;
            }
            *out = (l, r);
            direct[k] = 0.5 * (bus[3].0 + bus[3].1);
            b2[k] = bus[4];
        }
        let l = self.down[0].down(outs[0].0, outs[1].0) * amp;
        let r = self.down[1].down(outs[0].1, outs[1].1) * amp;
        let d = self.down_d.down(direct[0], direct[1]) * amp;
        if p.send_active[1] {
            self.bus3 = (
                self.down_c[0].down(b3[0].0, b3[1].0) * amp,
                self.down_c[1].down(b3[0].1, b3[1].1) * amp,
            );
        }
        self.bus2 = (
            self.down_b[0].down(b2[0].0, b2[1].0) * amp,
            self.down_b[1].down(b2[0].1, b2[1].1) * amp,
        );
        let a = (pan + 1.0) * std::f32::consts::FRAC_PI_4;
        (
            l * a.cos() * std::f32::consts::SQRT_2,
            r * a.sin() * std::f32::consts::SQRT_2,
            d,
        )
    }
}

pub const BLOCK_MAX: usize = 256;
pub const SUB: usize = 64;
const SUBS: usize = BLOCK_MAX / SUB;

pub struct VoiceOut {
    l: [f32; BLOCK_MAX],
    r: [f32; BLOCK_MAX],
    d: [f32; BLOCK_MAX],
    b2l: [f32; BLOCK_MAX],
    b2r: [f32; BLOCK_MAX],
    b3l: [f32; BLOCK_MAX],
    b3r: [f32; BLOCK_MAX],
    fx: [[f32; FX_DESTS]; SUBS],
    alive: [bool; SUBS],
}

impl VoiceOut {
    fn new() -> Box<Self> {
        Box::new(VoiceOut {
            l: [0.0; BLOCK_MAX],
            r: [0.0; BLOCK_MAX],
            d: [0.0; BLOCK_MAX],
            b2l: [0.0; BLOCK_MAX],
            b2r: [0.0; BLOCK_MAX],
            b3l: [0.; BLOCK_MAX],
            b3r: [0.; BLOCK_MAX],
            fx: [[0.0; FX_DESTS]; SUBS],
            alive: [false; SUBS],
        })
    }
}

pub struct Block {
    pub l: [f32; BLOCK_MAX],
    pub r: [f32; BLOCK_MAX],
    pub d: [f32; BLOCK_MAX],
    pub b2l: [f32; BLOCK_MAX],
    pub b2r: [f32; BLOCK_MAX],
    pub b3l: [f32; BLOCK_MAX],
    pub b3r: [f32; BLOCK_MAX],
    pub fx: [[f32; FX_DESTS]; SUBS],
}

impl Block {
    pub fn new() -> Box<Self> {
        Box::new(Block {
            l: [0.0; BLOCK_MAX],
            r: [0.0; BLOCK_MAX],
            d: [0.0; BLOCK_MAX],
            b2l: [0.0; BLOCK_MAX],
            b2r: [0.0; BLOCK_MAX],
            b3l: [0.; BLOCK_MAX],
            b3r: [0.; BLOCK_MAX],
            fx: [[0.0; FX_DESTS]; SUBS],
        })
    }
}

pub struct Synth {
    pub patch: Arc<Patch>,
    voices: Vec<Voice>,
    clock: u64,
    held: Vec<u8>,
    sr: f32,
    pub bpm: f32,
    last_pitch: Option<f32>,
    time: f64,
    outs: Vec<Box<VoiceOut>>,
}

impl Synth {
    pub fn new(patch: Patch, sr: u32) -> Self {
        for t in &patch.table {
            table::get(t);
        }
        Self {
            patch: Arc::new(patch),
            voices: (0..MAX_VOICES)
                .map(|i| Voice::new(0x1234_5677u32.wrapping_mul(i as u32 + 1)))
                .collect(),
            clock: 0,
            held: Vec::new(),
            sr: sr as f32,
            bpm: 120.0,
            last_pitch: None,
            time: 0.0,
            outs: (0..MAX_VOICES).map(|_| VoiceOut::new()).collect(),
        }
    }

    pub fn prepare_layers(&mut self, bank: &Bank) {
        for (n, voice) in self.voices.iter_mut().enumerate() {
            for (i, layer) in bank.layers.iter().enumerate() {
                voice.players[i] = layer
                    .as_ref()
                    .and_then(|l| Player::new(l, (n * 17 + i + 1) as u32));
            }
        }
    }

    pub fn set_patch(&mut self, patch: Patch) {
        for (i, name) in patch.table.iter().enumerate() {
            let wave = match patch.layer(i) {
                Some(Layer::Wave(w)) => w.clone(),
                Some(_) => continue,
                None => table::get(name),
            };
            for v in self.voices.iter_mut().filter(|v| v.active()) {
                v.osc[i].table = wave.clone();
            }
        }
        for (i, lfo) in patch.lfo.iter().enumerate() {
            let old = &self.patch.lfo[i];
            if old.shape != lfo.shape
                || old.mode != lfo.mode
                || (i == 0 && patch.impact.model != self.patch.impact.model)
            {
                for v in self.voices.iter_mut().filter(|v| v.active()) {
                    v.lfo[i].retrigger(lfo, v.age as u32, self.time, self.bpm);
                }
            }
        }
        self.patch = Arc::new(patch);
    }

    pub fn note_on(&mut self, key: u8, vel: u8) {
        self.note_on_x(key, vel, &crate::daw::model::NoteX::default());
    }

    pub fn note_on_x(&mut self, key: u8, vel: u8, x: &crate::daw::model::NoteX) {
        self.clock += 1;
        let p = self.patch.clone();
        self.held.retain(|&k| k != key);
        self.held.push(key);
        let last = self.last_pitch;
        let here = key as f32 + x.fine / 100.0;
        if p.mono {
            let v = &mut self.voices[0];
            let sounding = v.active() && v.gate;
            let from = if p.glide > 0.0 && (sounding || !p.legato) {
                self.last_pitch
            } else {
                None
            };
            v.start(
                &p,
                (key, vel),
                self.clock,
                from,
                !(p.legato && sounding),
                (self.time, self.bpm),
            );
            v.apply_x(x, last);
            self.last_pitch = Some(here);
            return;
        }
        let limit = p.poly.min(MAX_VOICES);
        let pick = (0..limit)
            .find(|&i| !self.voices[i].active())
            .or_else(|| {
                (0..limit)
                    .filter(|&i| !self.voices[i].gate)
                    .min_by_key(|&i| self.voices[i].age)
            })
            .unwrap_or_else(|| (0..limit).min_by_key(|&i| self.voices[i].age).unwrap_or(0));
        let from = if p.glide > 0.0 { self.last_pitch } else { None };
        self.voices[pick].start(
            &p,
            (key, vel),
            self.clock,
            from,
            true,
            (self.time, self.bpm),
        );
        self.voices[pick].apply_x(x, last);
        self.last_pitch = Some(here);
    }

    pub fn note_off(&mut self, key: u8) {
        self.held.retain(|&k| k != key);
        let p = self.patch.clone();
        if p.mono {
            if let Some(&back) = self.held.last() {
                let v = &mut self.voices[0];
                if v.key == key {
                    v.target = back as f32;
                    v.key = back;
                }
                return;
            }
        }
        for v in &mut self.voices {
            if v.key == key && v.gate {
                v.release();
            }
        }
    }

    pub fn all_off(&mut self) {
        self.held.clear();
        for v in &mut self.voices {
            v.release();
        }
    }

    pub fn kill(&mut self) {
        self.held.clear();
        for i in 0..self.voices.len() {
            self.voices[i] = Voice::new(0x1234_5677u32.wrapping_mul(i as u32 + 1));
        }
    }

    pub fn render(&mut self, left: &mut [f32], right: &mut [f32]) {
        let p = self.patch.clone();
        let (sr, bpm) = (self.sr, self.bpm);
        for v in self.voices.iter_mut().filter(|v| v.active()) {
            for i in 0..left.len() {
                let (l, r, d) = v.tick(&p, sr, bpm);
                left[i] += (l + d) * p.vol;
                right[i] += (r + d) * p.vol;
            }
        }
        self.time += left.len() as f64 / sr as f64;
    }

    #[cfg(test)]
    pub fn render_split(&mut self, left: &mut [f32], right: &mut [f32], direct: &mut [f32]) {
        let p = self.patch.clone();
        let (sr, bpm) = (self.sr, self.bpm);
        for v in self.voices.iter_mut().filter(|v| v.active()) {
            for i in 0..left.len() {
                let (l, r, d) = v.tick(&p, sr, bpm);
                left[i] += l * p.vol;
                right[i] += r * p.vol;
                direct[i] += d * p.vol;
            }
        }
        self.time += left.len() as f64 / sr as f64;
    }

    #[cfg(test)]
    pub fn render_bus(
        &mut self,
        left: &mut [f32],
        right: &mut [f32],
        direct: &mut [f32],
        b2l: &mut [f32],
        b2r: &mut [f32],
    ) {
        let p = self.patch.clone();
        let (sr, bpm) = (self.sr, self.bpm);
        for v in self.voices.iter_mut().filter(|v| v.active()) {
            for i in 0..left.len() {
                let (l, r, d) = v.tick(&p, sr, bpm);
                left[i] += l * p.vol;
                right[i] += r * p.vol;
                direct[i] += d * p.vol;
                b2l[i] += v.bus2.0 * p.vol;
                b2r[i] += v.bus2.1 * p.vol;
            }
        }
        self.time += left.len() as f64 / sr as f64;
    }

    pub fn render_block(&mut self, n: usize, bus2: bool, out: &mut Block) {
        use crate::daw::pool::Disjoint;
        let n = n.min(BLOCK_MAX);
        let p = self.patch.clone();
        let (sr, bpm) = (self.sr, self.bpm);
        let mut act = [0usize; MAX_VOICES];
        let mut cnt = 0;
        for (i, v) in self.voices.iter().enumerate() {
            if v.active() {
                act[cnt] = i;
                cnt += 1;
            }
        }
        {
            let voices = Disjoint::new(&mut self.voices);
            let outs = Disjoint::new(&mut self.outs);
            let job = |t: usize| {
                let i = act[t];
                let (v, o) = unsafe { (voices.get(i), outs.get(i)) };
                let mut end = 0;
                for j in 0..n.div_ceil(SUB) {
                    let (a, b) = (j * SUB, ((j + 1) * SUB).min(n));
                    if !v.active() {
                        break;
                    }
                    for k in a..b {
                        let (l, r, d) = v.tick(&p, sr, bpm);
                        o.l[k] = l * p.vol;
                        o.r[k] = r * p.vol;
                        o.d[k] = d * p.vol;
                        if p.send_active[1] {
                            o.b3l[k] = v.bus3.0 * p.vol;
                            o.b3r[k] = v.bus3.1 * p.vol;
                        }
                        if bus2 {
                            o.b2l[k] = v.bus2.0 * p.vol;
                            o.b2r[k] = v.bus2.1 * p.vol;
                        }
                    }
                    o.fx[j] = v.fx_m;
                    o.alive[j] = v.active();
                    end = b;
                }
                for buf in [
                    &mut o.l, &mut o.r, &mut o.d, &mut o.b2l, &mut o.b2r, &mut o.b3l, &mut o.b3r,
                ] {
                    buf[end..n].fill(0.0);
                }
                o.alive[end.div_ceil(SUB)..SUBS].fill(false);
            };
            crate::daw::pool::voices(cnt, job);
        }
        for buf in [
            &mut out.l,
            &mut out.r,
            &mut out.d,
            &mut out.b2l,
            &mut out.b2r,
            &mut out.b3l,
            &mut out.b3r,
        ] {
            buf[..n].fill(0.0);
        }
        for &i in &act[..cnt] {
            let o = &self.outs[i];
            for k in 0..n {
                out.l[k] += o.l[k];
                out.r[k] += o.r[k];
                out.d[k] += o.d[k];
            }
            if p.send_active[1] {
                for k in 0..n {
                    out.b3l[k] += o.b3l[k];
                    out.b3r[k] += o.b3r[k];
                }
            }
            if bus2 {
                for k in 0..n {
                    out.b2l[k] += o.b2l[k];
                    out.b2r[k] += o.b2r[k];
                }
            }
        }
        for j in 0..n.div_ceil(SUB) {
            out.fx[j] = act[..cnt]
                .iter()
                .filter(|&&i| self.outs[i].alive[j])
                .max_by_key(|&&i| self.voices[i].age)
                .map(|&i| self.outs[i].fx[j])
                .unwrap_or([0.0; FX_DESTS]);
        }
        self.time += n as f64 / sr as f64;
    }

    pub fn live(&self) -> super::live::Snap {
        match self
            .voices
            .iter()
            .filter(|v| v.active())
            .max_by_key(|v| v.age)
        {
            Some(v) => super::live::Snap {
                lfo: std::array::from_fn(|i| (v.lfo[i].phase(), v.lfo_last[i])),
                pos: v.live_pos,
                warp: v.live_warp,
                on: true,
            },
            None => super::live::Snap::default(),
        }
    }

    pub fn uses_bus2(&self) -> bool {
        let p = &self.patch;
        p.send_active[0]
            || p.route.contains(&Route::Bus2)
            || p.sub_route == Route::Bus2
            || p.noise_route == Route::Bus2
            || p.gran_route == Route::Bus2
    }

    pub fn set_clock(&mut self, secs: f64) {
        self.time = secs.max(0.0);
    }

    pub fn fx_mod(&self) -> [f32; FX_DESTS] {
        self.voices
            .iter()
            .filter(|v| v.active())
            .max_by_key(|v| v.age)
            .map(|v| v.fx_m)
            .unwrap_or([0.0; FX_DESTS])
    }

    #[cfg(test)]
    pub fn voices_on(&self) -> usize {
        self.voices.iter().filter(|v| v.active()).count()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::daw::forge::patch::{Patch, values};

    #[test]
    fn separate_sends_reach_audio() {
        let p = Patch::from_map(&values(&[
            ("send1_0".into(), 0.5),
            ("a_on".into(), 1.),
            ("a_route".into(), 5.),
        ]));
        let mut synth = Synth::new(p, 48000);
        synth.note_on(36, 100);
        let mut block = Block::new();
        synth.render_block(256, true, &mut block);
        assert!(block.b2l.iter().any(|x| x.abs() > 0.001));
        assert!(block.l.iter().all(|x| x.abs() < 0.0001));
    }

    #[test]
    fn held_note_follows_table_change() {
        let mut p = Patch::from_map(&values(&[]));
        let mut synth = Synth::new(p.clone(), 48000);
        synth.note_on(36, 100);
        p.table[0] = "analog".into();
        if Arc::ptr_eq(&synth.voices[0].osc[0].table, &table::get("analog")) {
            p.table[0] = "pwm".into();
        }
        let next = table::get(&p.table[0]);
        synth.set_patch(p);
        assert!(Arc::ptr_eq(&synth.voices[0].osc[0].table, &next));
    }

    fn render(p: Patch, notes: &[u8], secs: f32) -> (Vec<f32>, Vec<f32>) {
        let sr = 48000;
        let mut s = Synth::new(p, sr);
        for &k in notes {
            s.note_on(k, 110);
        }
        let n = (secs * sr as f32) as usize;
        let (mut l, mut r) = (vec![0.0; n], vec![0.0; n]);
        for c in 0..n / 256 {
            s.render(
                &mut l[c * 256..(c + 1) * 256],
                &mut r[c * 256..(c + 1) * 256],
            );
        }
        (l, r)
    }

    #[test]
    fn note_properties_reach_the_forge_voice() {
        use crate::daw::model::NoteX;
        let p = Patch::from_map(&values(&[]));
        let mut s = Synth::new(p.clone(), 48000);
        s.note_on_x(
            60,
            100,
            &NoteX {
                pan: -0.9,
                ..NoteX::default()
            },
        );
        let (mut a, mut b) = (vec![0.0; 9600], vec![0.0; 9600]);
        s.render(&mut a, &mut b);
        let e = |v: &[f32]| v.iter().map(|x| x * x).sum::<f32>();
        assert!(e(&a) > e(&b) * 5.0, "панорама: {} / {}", e(&a), e(&b));
        let mut s = Synth::new(p, 48000);
        s.note_on(60, 100);
        s.note_on_x(
            64,
            100,
            &NoteX {
                fine: -25.0,
                slide: true,
                ..NoteX::default()
            },
        );
        let v = s
            .voices
            .iter()
            .filter(|v| v.gate)
            .max_by_key(|v| v.age)
            .unwrap();
        assert!(
            (v.target - 63.75).abs() < 1e-5 && (v.pitch - 60.0).abs() < 1e-5 && v.slide,
            "цель {} высота {}",
            v.target,
            v.pitch
        );
        s.render(&mut a, &mut b);
        let v = s
            .voices
            .iter()
            .filter(|v| v.gate)
            .max_by_key(|v| v.age)
            .unwrap();
        assert!((v.pitch - 63.75).abs() < 0.01, "слайд дошёл: {}", v.pitch);
    }

    #[test]
    fn default_patch_sounds_and_releases() {
        let p = Patch::from_map(&values(&[]));
        let (l, _r) = render(p.clone(), &[60, 64, 67], 0.3);
        let peak = l.iter().fold(0.0f32, |m, x| m.max(x.abs()));
        assert!(peak > 0.05 && peak < 4.0, "пик {peak}");
        let mut s = Synth::new(p, 48000);
        s.note_on(60, 100);
        let (mut a, mut b) = (vec![0.0; 4800], vec![0.0; 4800]);
        s.render(&mut a, &mut b);
        s.note_off(60);
        for _ in 0..40 {
            a.fill(0.0);
            b.fill(0.0);
            s.render(&mut a, &mut b);
        }
        assert_eq!(s.voices_on(), 0, "голос не отпустило");
    }

    #[test]
    fn block_render_matches_the_old_path() {
        let kv: Vec<(String, f32)> = vec![
            ("a_uni".into(), 5.0),
            ("e1_r".into(), 0.3),
            ("m1_src".into(), 5.0),
            ("m1_dst".into(), Dest::FxDistDrive as usize as f32),
            ("m1_amt".into(), 0.6),
            ("b_on".into(), 1.0),
            ("sub_on".into(), 1.0),
        ];
        let p = Patch::from_map(&values(&kv));
        let (mut old, mut new) = (Synth::new(p.clone(), 48_000), Synth::new(p, 48_000));
        let mut blk = Block::new();
        for (step, keys) in [&[60u8, 64, 67][..], &[], &[48, 72], &[], &[]]
            .iter()
            .enumerate()
        {
            for &k in keys.iter() {
                old.note_on(k, 100);
                new.note_on(k, 100);
            }
            if step == 1 {
                old.note_off(60);
                new.note_off(60);
            }
            let n = 200;
            new.render_block(n, false, &mut blk);
            for j in 0..n.div_ceil(SUB) {
                let m = (n - j * SUB).min(SUB);
                let (mut l, mut r, mut d) = (vec![0.0; m], vec![0.0; m], vec![0.0; m]);
                old.render_split(&mut l, &mut r, &mut d);
                assert_eq!(
                    &l[..],
                    &blk.l[j * SUB..j * SUB + m],
                    "шаг {step}.{j}: левый канал"
                );
                assert_eq!(
                    &d[..],
                    &blk.d[j * SUB..j * SUB + m],
                    "шаг {step}.{j}: прямой выход"
                );
                assert_eq!(
                    old.fx_mod(),
                    blk.fx[j],
                    "шаг {step}.{j}: модуляция эффектов"
                );
            }
        }
    }

    #[test]
    fn s2_wavetable_c() {
        let run = |t| {
            let p = Patch::from_map(&values(&[
                ("a_on".into(), 0.0),
                ("c_on".into(), 1.0),
                ("c_mode".into(), 6.0),
                ("c_table".into(), t),
                ("c_rand".into(), 0.0),
            ]));
            render(p, &[60], 0.1).0
        };
        let (a, b) = (run(0.0), run(5.0));
        assert!(a.iter().zip(b).any(|(a, b)| (a - b).abs() > 0.01));
    }

    #[test]
    fn heavy_patch_is_finite() {
        let p = Patch::from_map(&values(&[
            ("a_table".into(), 4.0),
            ("a_uni".into(), 8.0),
            ("a_warp".into(), 8.0),
            ("a_wamt".into(), 0.6),
            ("b_on".into(), 1.0),
            ("b_table".into(), 5.0),
            ("f1_type".into(), 8.0),
            ("f1_res".into(), 0.9),
            ("vd_on".into(), 1.0),
            ("vd_shape".into(), 2.0),
            ("vd_drive".into(), 0.9),
            ("m1_src".into(), 5.0),
            ("m1_dst".into(), 1.0),
            ("m1_amt".into(), 1.0),
            ("l1_sync".into(), 7.0),
            ("sub_on".into(), 1.0),
        ]));
        let (l, r) = render(p, &[36], 0.5);
        assert!(l.iter().chain(r.iter()).all(|x| x.is_finite()));
        let peak = l.iter().fold(0.0f32, |m, x| m.max(x.abs()));
        assert!(peak > 0.05 && peak < 8.0, "пик {peak}");
    }

    #[test]
    fn bus2_route_goes_only_to_bus2() {
        let p = Patch::from_map(&values(&[("a_route".into(), 6.0)]));
        let mut s = Synth::new(p, 48000);
        assert!(s.uses_bus2());
        s.note_on(60, 100);
        let n = 4800;
        let (mut l, mut r, mut d, mut bl, mut br) = (
            vec![0.0; n],
            vec![0.0; n],
            vec![0.0; n],
            vec![0.0; n],
            vec![0.0; n],
        );
        s.render_bus(&mut l, &mut r, &mut d, &mut bl, &mut br);
        let e = |v: &[f32]| v.iter().map(|x| x * x).sum::<f32>();
        assert!(e(&bl) > 1.0, "в шине 2 тихо");
        assert!(e(&l) < 1e-6, "основной выход должен молчать");
    }

    #[test]
    fn lfo_can_drive_a_macro() {
        let p = Patch::from_map(&values(&[
            ("l1_shape".into(), 4.0),
            ("l1_rate".into(), 4.0),
            ("m1_src".into(), 5.0),
            ("m1_dst".into(), Dest::Mac1 as usize as f32),
            ("m1_amt".into(), 1.0),
            ("m2_src".into(), 16.0),
            ("m2_dst".into(), Dest::ALevel as usize as f32),
            ("m2_amt".into(), -0.7),
        ]));
        let (l, _r) = render(p, &[60], 1.0);
        let rms = |a: &[f32]| (a.iter().map(|x| x * x).sum::<f32>() / a.len() as f32).sqrt();
        let (q1, q2) = (rms(&l[1000..5000]), rms(&l[7000..11000]));
        assert!(
            (q1 / q2.max(1e-6) - 1.0).abs() > 0.3,
            "громкость не качается: {q1} {q2}"
        );
    }
}
