
use std::collections::VecDeque;
use std::fs::File;
use std::sync::atomic::Ordering;
use std::sync::mpsc::{Receiver, Sender, channel};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use cpal::traits::{DeviceTrait, StreamTrait};
use rustysynth::{SoundFont, Synthesizer, SynthesizerSettings};

use super::fx::{Comp, DeEsser, Delay, Reverb, Tune, VocalExpand, db};
use super::model::{ChanDef, FxDef, FxKind, Gen, InsertDef, NoteEv, Project, Target};
use super::sampler::SamplerRt;
use super::synth::SynthRt;

pub enum Cmd {
    Load(Arc<Project>),
    Play(f64),
    Stop,
    Loop(Option<(f64, f64)>),
    Tempo(f64),
    Metronome(Option<(f64, u32)>),
    Chan(usize, f32, f32, bool, bool),
    FaustParams(usize, Vec<(String, f32)>),
    VstParams(usize, Vec<(u32, f64)>),
    Insert(usize, InsertDef),
    Audition(usize, u8, u8),
    Preview(Option<Arc<super::model::Sample>>),
    Compare(Arc<super::model::Sample>),
    KeyOn(usize, u8, u8),
    KeyOff(usize, u8),
    Arm(Option<usize>),
    Record {
        at: f64,
        count: f64,
        unit: f64,
        per: u32,
    },
    RecordStop,
    Route(String, String),
    Setup(super::io::Setup),
    XrunsReset,
}

pub struct Take {
    pub channel: usize,
    pub start: f64,
    pub sr: u32,
    pub samples: Vec<f32>,
    pub group: u64,
    pub pass: u32,
}

#[derive(Clone)]
pub struct Status {
    pub ready: bool,
    pub playing: bool,
    pub beat: f64,
    pub length: f64,
    pub tempo: f64,
    pub meters: Vec<f32>,
    pub ins_meters: Vec<f32>,
    pub ins_gr: Vec<f32>,
    pub eq_dyn: Vec<(usize, usize, [f32; 3])>,
    pub gr: Vec<(usize, usize, f32)>,
    pub tune: Vec<(usize, usize, f32)>,
    pub lufs_s: f32,
    pub lufs_m: f32,
    pub true_peak: f32,
    pub program: (f32, f32, f32),
    pub master: (f32, f32),
    pub error: String,
    pub lit: Vec<(usize, u8)>,
    pub recording: bool,
    pub counting: bool,
    pub input_ok: bool,
    pub rec_at: f64,
    pub rec_peaks: Vec<f32>,
    pub preview_at: f64,
    pub load: f32,
    pub xruns: u64,
    pub period: u32,
    pub latency_ms: f32,
    pub threads: usize,
    pub rate: u32,
}

impl Default for Status {
    fn default() -> Self {
        Self {
            ready: Default::default(),
            playing: Default::default(),
            beat: Default::default(),
            length: Default::default(),
            tempo: Default::default(),
            meters: Default::default(),
            ins_meters: Default::default(),
            ins_gr: Default::default(),
            eq_dyn: Default::default(),
            gr: Default::default(),
            tune: Default::default(),
            lufs_s: -70.0,
            lufs_m: -70.0,
            true_peak: Default::default(),
            program: (-70.0, 0.0, -120.0),
            master: Default::default(),
            error: Default::default(),
            lit: Default::default(),
            recording: Default::default(),
            counting: Default::default(),
            input_ok: Default::default(),
            rec_at: Default::default(),
            rec_peaks: Default::default(),
            preview_at: -1.0,
            load: Default::default(),
            xruns: Default::default(),
            period: Default::default(),
            latency_ms: Default::default(),
            threads: Default::default(),
            rate: Default::default(),
        }
    }
}

pub static STATUS: Mutex<Option<Status>> = Mutex::new(None);
static TX: Mutex<Option<Sender<Cmd>>> = Mutex::new(None);
static TAKE: Mutex<VecDeque<Take>> = Mutex::new(VecDeque::new());

pub fn take_ready() -> Option<Take> {
    TAKE.lock().unwrap().pop_front()
}

pub fn send(c: Cmd) {
    if let Some(tx) = TX.lock().unwrap().as_ref() {
        let _ = tx.send(c);
    }
}

pub fn status() -> Status {
    STATUS.lock().unwrap().clone().unwrap_or_default()
}

pub fn eq_dyn(ins: usize, slot: usize) -> [f32; 3] {
    STATUS
        .lock()
        .ok()
        .and_then(|g| {
            g.as_ref().and_then(|st| {
                st.eq_dyn
                    .iter()
                    .find(|v| v.0 == ins && v.1 == slot)
                    .map(|v| v.2)
            })
        })
        .unwrap_or_default()
}

pub fn tune_heard(ins: usize, slot: usize) -> f32 {
    STATUS
        .lock()
        .ok()
        .and_then(|g| {
            g.as_ref().and_then(|st| {
                st.tune
                    .iter()
                    .find(|v| v.0 == ins && v.1 == slot)
                    .map(|v| v.2)
            })
        })
        .unwrap_or(0.0)
}

pub fn take_gr(ins: usize, slot: usize) -> f32 {
    let Ok(mut g) = STATUS.lock() else { return 0.0 };
    let Some(st) = g.as_mut() else { return 0.0 };
    st.gr
        .iter_mut()
        .find(|v| v.0 == ins && v.1 == slot)
        .map_or(0.0, |v| std::mem::take(&mut v.2))
}

pub fn soundfont_path() -> Option<std::path::PathBuf> {
    let path = super::model::music_root().join("soundfonts/GeneralUser-GS.sf2");
    path.is_file().then_some(path)
}

fn load_soundfont() -> Result<Arc<SoundFont>, String> {
    let path = soundfont_path().ok_or("банк GeneralUser-GS.sf2 не найден")?;
    let mut f = File::open(&path).map_err(|e| e.to_string())?;
    Ok(Arc::new(
        SoundFont::new(&mut f).map_err(|e| format!("банк: {e:?}"))?,
    ))
}

pub fn start() {
    let mut g = TX.lock().unwrap();
    if g.is_some() {
        return;
    }
    let (tx, rx) = channel::<Cmd>();
    let started = std::thread::Builder::new()
        .name("ely-daw".into())
        .spawn(move || {
            if let Err(e) = run(rx) {
                eprintln!("студия: {e}");
                let mut slot = STATUS.lock().unwrap();
                let s = slot.get_or_insert_with(Default::default);
                s.error = e;
                s.ready = false;
            }
            TX.lock().unwrap().take();
        });
    match started {
        Ok(_) => *g = Some(tx),
        Err(error) => {
            let mut slot = STATUS.lock().unwrap();
            let s = slot.get_or_insert_with(Default::default);
            s.error = format!("Не запустился звуковой поток. {error}");
            s.ready = false;
        }
    }
}

enum GenRt {
    Gm(Box<Synthesizer>, i32),
    Smp(SamplerRt),
    Syn(SynthRt),
    Voice(super::voice::Rack),
    Vst(Box<super::vst3::Plugin>),
    Silent,
}

impl GenRt {
    fn new(g: &Gen, sf: Option<&Arc<SoundFont>>, sr: u32) -> GenRt {
        match g {
            Gen::Gm { program, drums } => {
                let Some(sf) = sf else { return GenRt::Silent };
                let mut st = SynthesizerSettings::new(sr as i32);
                st.enable_reverb_and_chorus = false; // Effects run on mixer inserts.
                st.maximum_polyphony = 48;
                match Synthesizer::new(sf, &st) {
                    Ok(mut s) => {
                        let ch = if *drums { 9 } else { 0 };
                        if !drums {
                            s.process_midi_message(ch, 0xC0, (*program).clamp(0, 127), 0);
                        }
                        GenRt::Gm(Box::new(s), ch)
                    }
                    Err(_) => GenRt::Silent,
                }
            }
            Gen::Sampler(s, o) => GenRt::Smp(SamplerRt::new(s.clone(), o.clone(), sr)),
            Gen::Synth(p) => GenRt::Syn(SynthRt::new(p.clone(), sr)),
            Gen::Faust(id, p) => super::voice::Rack::new(id, sr, p)
                .map(GenRt::Voice)
                .unwrap_or(GenRt::Silent),
            Gen::Vst3(path, state, params) => {
                match super::vst3::Plugin::load(std::path::Path::new(path), sr, 1024) {
                    Ok(mut pl) => {
                        pl.set_state(&state.0, &state.1);
                        pl.set_params(params);
                        GenRt::Vst(Box::new(pl))
                    }
                    Err(e) => {
                        eprintln!("VST3 {path}: {e}");
                        GenRt::Silent
                    }
                }
            }
            Gen::Silent | Gen::MissingVst(_) | Gen::MissingSample(_) => GenRt::Silent,
        }
    }
    fn on(&mut self, k: u8, v: u8) {
        self.on_x(k, v, &super::model::NoteX::default());
    }

    fn on_x(&mut self, k: u8, v: u8, x: &super::model::NoteX) {
        match self {
            GenRt::Gm(s, ch) => {
                let bend = (8192.0 + f64::from(x.fine) / 200.0 * 8192.0)
                    .round()
                    .clamp(0.0, 16383.0) as i32;
                s.process_midi_message(*ch, 0xE0, bend & 0x7f, bend >> 7);
                s.process_midi_message(
                    *ch,
                    0xB0,
                    10,
                    ((x.pan + 1.0) * 63.5).round().clamp(0.0, 127.0) as i32,
                );
                s.note_on(*ch, k as i32, v as i32)
            }
            GenRt::Smp(s) => s.note_on_x(k, v, x),
            GenRt::Syn(s) => s.note_on_x(k, v, x),
            GenRt::Voice(s) => s.note_on_x(k, v, x),
            GenRt::Vst(p) => p.note(0, true, k, v),
            GenRt::Silent => {}
        }
    }

    fn off(&mut self, k: u8) {
        match self {
            GenRt::Gm(s, ch) => s.note_off(*ch, k as i32),
            GenRt::Smp(s) => s.note_off(k),
            GenRt::Syn(s) => s.note_off(k),
            GenRt::Voice(s) => s.note_off(k),
            GenRt::Vst(p) => p.note(0, false, k, 0),
            GenRt::Silent => {}
        }
    }
    fn all_off(&mut self) {
        match self {
            GenRt::Gm(s, _) => s.note_off_all(false),
            GenRt::Smp(s) => s.all_off(),
            GenRt::Syn(s) => s.all_off(),
            GenRt::Voice(s) => s.all_off(),
            GenRt::Vst(p) => p.all_off(),
            GenRt::Silent => {}
        }
    }
    fn cut(&mut self) {
        match self {
            GenRt::Gm(s, _) => s.note_off_all(true),
            GenRt::Smp(s) => s.cut(),
            GenRt::Syn(s) => s.kill(),
            GenRt::Voice(s) => s.kill(),
            GenRt::Vst(p) => p.all_off(),
            GenRt::Silent => {}
        }
    }
    fn render(&mut self, l: &mut [f32], r: &mut [f32]) {
        match self {
            GenRt::Gm(s, _) => s.render(l, r),
            GenRt::Smp(s) => {
                l.fill(0.0);
                r.fill(0.0);
                s.render(l, r)
            }
            GenRt::Syn(s) => {
                l.fill(0.0);
                r.fill(0.0);
                s.render(l, r)
            }
            GenRt::Voice(s) => s.render(l, r),
            GenRt::Vst(p) => p.process(None, l, r),
            GenRt::Silent => {
                l.fill(0.0);
                r.fill(0.0);
            }
        }
    }
}

#[derive(Clone, Copy)]
enum Ev {
    Off(u8),
    Cut,
    On(u8, u8, super::model::NoteX),
}

impl Ev {
    fn rank(&self) -> u8 {
        match self {
            Ev::Off(_) => 0,
            Ev::Cut => 1,
            Ev::On(..) => 2,
        }
    }
}

struct ChanRt {
    sig: String,
    def: ChanDef,
    generator: GenRt,
    notes: Vec<NoteEv>,
    props: Vec<super::model::NoteX>,
    longest_note: f64,
    cur: usize,
    active: Vec<(u8, f64)>,
    l: Vec<f32>,
    r: Vec<f32>,
    peak: f32,
    ev: Vec<(usize, Ev)>,
}

enum FxSt {
    Eq(super::eq::Eq, Arc<Mutex<Vec<f32>>>),
    Filter(Box<super::fx_pro::Filter>),
    Drive(Box<super::fx_pro::Drive>),
    Chorus(Box<super::fx_pro::Chorus>),
    Delay(Delay),
    Reverb(Reverb),
    Comp(Comp),
    Gain,
    Limiter(Box<super::limiter::Limiter>),
    Stereo(f32),
    Clipper(Box<super::clipper::Clipper>),
    Pump(Box<super::ducker::Ducker>),
    Tune(Tune),
    DeEsser(DeEsser),
    Transient(Box<super::transient::Transient>),
    Carrier(Box<super::carrier::Carrier>),
    Impulse(Option<Box<super::impulse::Convolver>>),
    VocalExpand(VocalExpand),
    Master(super::fx::Master),
    Vst(
        std::sync::Arc<std::sync::Mutex<Option<Box<super::vst3::Plugin>>>>,
        Vec<f32>,
        Vec<f32>,
    ),
    Gross(super::fx::Gross),
    Vocoder(super::fx::Vocoder),
    Patcher(Box<Patch>),
    Scope(Arc<Mutex<Vec<f32>>>, Arc<Mutex<Vec<f32>>>),
    Forge(Box<super::forge::fx::Chain>, Vec<f32>, Vec<f32>, Vec<f32>),
}

struct FxRt {
    def: FxDef,
    st: FxSt,
    song: f64,
    dry: super::limiter::Lag,
}

fn sync_chain(old: Vec<FxRt>, defs: &[FxDef], sr: u32) -> Vec<FxRt> {
    let mut old: Vec<Option<FxRt>> = old.into_iter().map(Some).collect();
    defs.iter()
        .enumerate()
        .map(|(k, f)| {
            match old
                .get_mut(k)
                .and_then(|o| o.take_if(|x| x.def.kind == f.kind))
            {
                Some(mut x) => {
                    x.adopt(f.clone(), sr);
                    x
                }
                None => FxRt::new(f.clone(), sr),
            }
        })
        .collect()
}

pub(super) struct Patch {
    branches: Vec<Vec<FxRt>>,
    song: f64,
    split: super::fx::Split,
    bl: [Vec<f32>; 3],
    br: [Vec<f32>; 3],
}

impl Patch {
    fn new(defs: &[Vec<FxDef>], sr: u32) -> Patch {
        let branches = (0..3)
            .map(|b| {
                defs.get(b)
                    .map(|d| d.iter().map(|f| FxRt::new(f.clone(), sr)).collect())
                    .unwrap_or_default()
            })
            .collect();
        Patch {
            branches,
            song: f64::NAN,
            split: super::fx::Split::new(sr),
            bl: Default::default(),
            br: Default::default(),
        }
    }

    fn sync(&mut self, defs: &[Vec<FxDef>], sr: u32) {
        for (b, branch) in self.branches.iter_mut().enumerate() {
            let old = std::mem::take(branch);
            *branch = sync_chain(old, defs.get(b).map_or(&[][..], |d| &d[..]), sr);
        }
    }

    fn process(
        &mut self,
        l: &mut [f32],
        r: &mut [f32],
        sr: f32,
        tempo: f64,
        p: [f32; super::model::NP],
        mix: f32,
    ) {
        let n = l.len();
        let bands = p[3] >= 0.5;
        for b in 0..3 {
            self.bl[b].resize(n, 0.0);
            self.br[b].resize(n, 0.0);
        }
        if bands {
            for i in 0..n {
                let (a, m, h) = self.split.tick(0, l[i], p[4], p[5]);
                self.bl[0][i] = a;
                self.bl[1][i] = m;
                self.bl[2][i] = h;
                let (a, m, h) = self.split.tick(1, r[i], p[4], p[5]);
                self.br[0][i] = a;
                self.br[1][i] = m;
                self.br[2][i] = h;
            }
        } else {
            for b in 0..3 {
                self.bl[b].copy_from_slice(l);
                self.br[b].copy_from_slice(r);
            }
        }
        let gains: Vec<f32> = (0..3)
            .map(|b| {
                if p[b] <= -59.9 {
                    0.0
                } else {
                    super::fx::db(p[b])
                }
            })
            .collect();
        for b in 0..3 {
            if gains[b] == 0.0 {
                continue;
            }
            for fx in &mut self.branches[b] {
                fx.song = self.song;
                fx.process(&mut self.bl[b][..n], &mut self.br[b][..n], sr, tempo, None);
            }
        }
        for i in 0..n {
            let (mut ol, mut or) = (0.0, 0.0);
            for b in 0..3 {
                ol += self.bl[b][i] * gains[b];
                or += self.br[b][i] * gains[b];
            }
            l[i] += (ol - l[i]) * mix;
            r[i] += (or - r[i]) * mix;
        }
    }
}

impl FxRt {
    fn adopt(&mut self, def: FxDef, sr: u32) {
        if let FxSt::Patcher(pt) = &mut self.st {
            pt.sync(&def.branches, sr);
        }
        if let FxSt::Limiter(lim) = &mut self.st {
            let fresh = super::limiter::Limiter::new(sr as f32, def.p[3]);
            if fresh.lookahead() != lim.lookahead() {
                **lim = fresh;
            }
        }
        self.def = def;
    }

    fn new(def: FxDef, sr: u32) -> FxRt {
        Self::create(def, sr, true)
    }

    fn create(def: FxDef, sr: u32, live: bool) -> FxRt {
        let st = match def.kind {
            FxKind::Eq => FxSt::Eq(
                super::eq::Eq::default(),
                Arc::new(Mutex::new(Vec::with_capacity(SCOPE_N))),
            ),
            FxKind::Filter => FxSt::Filter(Box::default()),
            FxKind::Drive => FxSt::Drive(Box::default()),
            FxKind::Chorus => FxSt::Chorus(Box::new(super::fx_pro::Chorus::new(sr))),
            FxKind::Delay => FxSt::Delay(Delay::new(sr)),
            FxKind::Reverb => FxSt::Reverb(Reverb::new(sr)),
            FxKind::Comp => FxSt::Comp(Comp::default()),
            FxKind::Gain => FxSt::Gain,
            FxKind::Limiter => {
                FxSt::Limiter(Box::new(super::limiter::Limiter::new(sr as f32, def.p[3])))
            }
            FxKind::Stereo => FxSt::Stereo(0.0),
            FxKind::Clipper => FxSt::Clipper(Box::default()),
            FxKind::Pump => FxSt::Pump(Box::default()),
            FxKind::Tune => FxSt::Tune(Tune::new(sr)),
            FxKind::DeEsser => FxSt::DeEsser(DeEsser::default()),
            FxKind::Transient => FxSt::Transient(Box::default()),
            FxKind::Carrier => FxSt::Carrier(Box::new(super::carrier::Carrier::new(sr))),
            FxKind::Impulse => FxSt::Impulse(
                def.ir
                    .as_ref()
                    .map(|ir| Box::new(super::impulse::Convolver::new(ir, sr))),
            ),
            FxKind::VocalExpand => FxSt::VocalExpand(VocalExpand::default()),
            FxKind::Master => FxSt::Master(super::fx::Master::default()),
            FxKind::Gross => FxSt::Gross(super::fx::Gross::new(sr)),
            FxKind::Vocoder => FxSt::Vocoder(super::fx::Vocoder::new(sr)),
            FxKind::Patcher => FxSt::Patcher(Box::new(Patch::new(&def.branches, sr))),
            FxKind::Scope => FxSt::Scope(
                Arc::new(Mutex::new(Vec::with_capacity(SCOPE_N))),
                Arc::new(Mutex::new(Vec::with_capacity(SCOPE_N))),
            ),
            FxKind::Vst3 => {
                let cell = std::sync::Arc::new(std::sync::Mutex::new(None));
                if let Some(v) = def.vst.clone().filter(|_| live) {
                    let to = cell.clone();
                    std::thread::Builder::new()
                        .name("ely-vst3-fx".into())
                        .spawn(move || {
                            match super::vst3::Plugin::load(std::path::Path::new(&v.path), sr, 1024)
                            {
                                Ok(mut pl) => {
                                    pl.set_state(&v.state.0, &v.state.1);
                                    pl.set_params(&v.params);
                                    if let Ok(mut g) = to.lock() {
                                        *g = Some(Box::new(pl));
                                    }
                                }
                                Err(e) => eprintln!("VST3-эффект {}: {e}", v.path),
                            }
                        })
                        .ok();
                }
                FxSt::Vst(cell, Vec::new(), Vec::new())
            }
            FxKind::Forge(_) => FxSt::Forge(
                Box::new(super::forge::fx::Chain::new(sr)),
                Vec::new(),
                Vec::new(),
                Vec::new(),
            ),
        };
        FxRt {
            def,
            st,
            song: f64::NAN,
            dry: Default::default(),
        }
    }

    fn latency(&self, sr: u32) -> usize {
        if !self.def.on || self.def.mix <= 0.0 {
            return 0;
        }
        match &self.st {
            FxSt::Limiter(lim) => lim.latency(),
            FxSt::Master(_) => super::limiter::Limiter::new(sr as f32, 3.0).latency(),
            FxSt::Clipper(_) => super::clipper::os_latency(),
            FxSt::Vst(cell, ..) => cell
                .try_lock()
                .ok()
                .and_then(|g| g.as_ref().map(|p| p.latency as usize))
                .unwrap_or(0),
            FxSt::Patcher(pt) => pt
                .branches
                .iter()
                .map(|b| b.iter().map(|f| f.latency(sr)).sum::<usize>())
                .max()
                .unwrap_or(0),
            _ => 0,
        }
    }

    fn process(
        &mut self,
        l: &mut [f32],
        r: &mut [f32],
        sr: f32,
        tempo: f64,
        key: Option<(&[f32], &[f32])>,
    ) {
        if !self.def.on || self.def.mix <= 0.0 {
            return;
        }
        let lat = match &self.st {
            FxSt::Limiter(_) | FxSt::Clipper(_) if self.def.mix < 1.0 => self.latency(sr as u32),
            _ => 0,
        };
        let p = self.def.p;
        let song = self.song;
        let mix = self.def.mix;
        match &mut self.st {
            FxSt::DeEsser(fx) => return fx.process(l, r, sr, p, mix),
            FxSt::Transient(fx) => return fx.process(l, r, sr, p, mix),
            FxSt::Carrier(fx) => return fx.process(l, r, &p, mix),
            FxSt::Impulse(cv) => {
                if let Some(cv) = cv {
                    cv.process(l, r, mix);
                }
                return;
            }
            FxSt::VocalExpand(fx) => return fx.process(l, r, sr, p, mix),
            FxSt::Master(fx) => return fx.process(l, r, sr, p, mix),
            FxSt::Vocoder(v) => return v.process(l, r, key, p, mix),
            FxSt::Patcher(pt) => {
                pt.song = song;
                return pt.process(l, r, sr, tempo, p, mix);
            }
            FxSt::Chorus(c) => return c.process(l, r, sr, &p, mix),
            FxSt::Drive(d) => return d.process(l, r, sr, &p, mix),
            FxSt::Filter(f) => {
                let pos = song;
                return f.process(l, r, sr, tempo, pos.is_finite().then_some(pos), &p, mix);
            }
            FxSt::Pump(d) => {
                let pos = song;
                return d.process(l, r, sr, tempo, pos.is_finite().then_some(pos), key, p, mix);
            }
            FxSt::Gross(g) => {
                let pos = song;
                return g.process((l, r), sr, tempo, pos.is_finite().then_some(pos), p, mix);
            }
            FxSt::Scope(tap, tap2) => {
                let put = |t: &Arc<Mutex<Vec<f32>>>, a: &[f32], b: &[f32]| {
                    if let Ok(mut buf) = t.try_lock() {
                        buf.extend(a.iter().zip(b.iter()).map(|(x, y)| (x + y) * 0.5));
                        let over = buf.len().saturating_sub(SCOPE_N);
                        if over > 0 {
                            buf.drain(..over);
                        }
                    }
                };
                put(tap, l, r);
                if let Some((kl, kr)) = key {
                    put(tap2, kl, kr);
                }
                return;
            }
            FxSt::Vst(cell, dl, dr) => {
                let Ok(mut g) = cell.try_lock() else { return };
                let Some(pl) = g.as_mut() else { return };
                if let Some(v) = &self.def.vst {
                    pl.set_params(&v.params);
                }
                dl.clear();
                dl.extend_from_slice(l);
                dr.clear();
                dr.extend_from_slice(r);
                pl.process(Some((dl, dr)), l, r);
                if mix < 1.0 {
                    for k in 0..l.len() {
                        let (a, b) =
                            self.dry
                                .tick(dl[k], dr[k], (pl.latency as usize).min(480_000));
                        l[k] = a + (l[k] - a) * mix;
                        r[k] = b + (r[k] - b) * mix;
                    }
                }
                return;
            }
            FxSt::Forge(chain, last, dl, dr) => {
                let FxKind::Forge(i) = self.def.kind else {
                    return;
                };
                let pre = super::model::FORGE
                    .get(i as usize)
                    .copied()
                    .unwrap_or("ott");
                if last.as_slice() != &p[..] {
                    let mut kv: Vec<(String, f32)> = vec![(format!("fx_{pre}_on"), 1.0)];
                    kv.extend(
                        super::model::fx_params(self.def.kind)
                            .iter()
                            .enumerate()
                            .map(|(j, sp)| (format!("fx_{}", sp.key), p[j])),
                    );
                    chain.set(&kv);
                    *last = p.to_vec();
                }
                if mix < 1.0 {
                    dl.clear();
                    dl.extend_from_slice(l);
                    dr.clear();
                    dr.extend_from_slice(r);
                }
                chain.process(l, r, tempo as f32);
                if mix < 1.0 {
                    for k in 0..l.len() {
                        l[k] = dl[k] + (l[k] - dl[k]) * mix;
                        r[k] = dr[k] + (r[k] - dr[k]) * mix;
                    }
                }
                return;
            }
            _ => {}
        }
        let live_tap = EQ_TAPS.load(std::sync::atomic::Ordering::Relaxed);
        if let FxSt::Clipper(c) = &mut self.st {
            c.set(&p);
        }
        if let FxSt::Eq(e, tap) = &mut self.st {
            let dynp = e.dynamics(&p, sr, l, r, key);
            e.set(&dynp, sr);
            if EQ_TAPS.load(std::sync::atomic::Ordering::Relaxed)
                && let Ok(mut b) = tap.try_lock()
            {
                b.extend(l.iter().zip(r.iter()).map(|(a, c)| (a + c) * 0.5));
                let over = b.len().saturating_sub(SCOPE_N);
                if over > 0 {
                    b.drain(..over);
                }
            }
        }
        let one_pole = |hz: f32| 1.0 - (-std::f32::consts::TAU * hz / sr).exp();
        let tone: (f32, f32, usize) = match self.def.kind {
            FxKind::Delay => (
                if p[5] >= 19_999.0 {
                    1.0
                } else {
                    one_pole(p[5])
                },
                if p[4] <= 20.01 { 0.0 } else { one_pole(p[4]) },
                0,
            ),
            FxKind::Reverb => (
                1.0,
                if p[4] <= 20.01 { 0.0 } else { one_pole(p[4]) },
                (p[3].max(0.0) * 0.001 * sr) as usize,
            ),
            _ => (1.0, 0.0, 0),
        };
        let time = match self.def.kind {
            FxKind::Limiter => super::limiter::release_coef(p[2], sr),
            FxKind::Stereo => 1.0 - (-std::f32::consts::TAU * p[3] / sr).exp(),
            _ => 0.0,
        };
        for i in 0..l.len() {
            let (x, y) = (l[i], r[i]);
            let (wx, wy) = match &mut self.st {
                FxSt::Eq(e, _) => (e.tick(0, x), e.tick(1, y)),
                FxSt::Delay(d) => {
                    let n = (p[0] as f64 * 60.0 / tempo * sr as f64) as usize;
                    let (a, b) = d.process_tone(x, y, n, p[1], p[2] >= 0.5, (tone.0, tone.1));
                    (x * p[3] + a, y * p[3] + b)
                }
                FxSt::Reverb(rv) => {
                    let (a, b) =
                        rv.process_full(x, y, 0.7 + p[0] * 0.28, p[1] * 0.6, tone.2, tone.1);
                    (x * p[2] + a, y * p[2] + b)
                }
                FxSt::Comp(c) => {
                    let (kl, kr) = match key {
                        Some((kl, kr)) => (kl[i], kr[i]),
                        None => (x, y),
                    };
                    let g = c.gain_pro(kl, kr, sr, &p);
                    (x * g, y * g)
                }
                FxSt::Gain => {
                    let g = db(p[0]);
                    let (mut a, mut b) = if p[5] >= 0.5 { (y, x) } else { (x, y) };
                    if p[4] >= 0.5 {
                        let m = (a + b) * 0.5;
                        (a, b) = (m, m);
                    }
                    if p[2] >= 0.5 {
                        a = -a;
                    }
                    if p[3] >= 0.5 {
                        b = -b;
                    }
                    let pan = p[1].clamp(-1.0, 1.0);
                    let (gl, gr) = (
                        if pan > 0.0 { 1.0 - pan } else { 1.0 },
                        if pan < 0.0 { 1.0 + pan } else { 1.0 },
                    );
                    (a * g * gl, b * g * gr)
                }
                FxSt::Limiter(lim) => {
                    let input = db(p[1]);
                    lim.tick(x * input, y * input, db(p[0].min(0.0)), time)
                }
                FxSt::Stereo(low) => {
                    let mid = (x + y) * 0.5 * db(p[1]);
                    let side = (x - y) * 0.5;
                    *low = if p[3] == 0.0 {
                        0.0
                    } else {
                        *low + time * (side - *low)
                    };
                    let side = (side - *low) * p[0] * db(p[2]);
                    (mid + side, mid - side)
                }
                FxSt::Clipper(c) => c.tick(x, y, live_tap),
                FxSt::Tune(tune) => tune.process(x, y, sr, &p),
                FxSt::DeEsser(_)
                | FxSt::Transient(_)
                | FxSt::Carrier(_)
                | FxSt::Impulse(_)
                | FxSt::VocalExpand(_)
                | FxSt::Master(_)
                | FxSt::Pump(_)
                | FxSt::Chorus(_)
                | FxSt::Drive(_)
                | FxSt::Filter(_)
                | FxSt::Forge(..)
                | FxSt::Vst(..)
                | FxSt::Scope(..)
                | FxSt::Gross(_)
                | FxSt::Vocoder(_)
                | FxSt::Patcher(_) => unreachable!(),
            };
            let (dx, dy) = if lat > 0 {
                self.dry.tick(x, y, lat)
            } else {
                (x, y)
            };
            l[i] = if mix >= 1.0 { wx } else { dx + (wx - dx) * mix };
            r[i] = if mix >= 1.0 { wy } else { dy + (wy - dy) * mix };
        }
    }
}

pub const SCOPE_N: usize = 8192;

type ScopeTap = ((usize, usize), Arc<Mutex<Vec<f32>>>);
static SCOPES: Mutex<Vec<ScopeTap>> = Mutex::new(Vec::new());

pub const SPLICE_FADE: f64 = 0.006;

pub fn edge_fades(clip: &super::model::AudioDef, tempo: f64) -> (f64, f64) {
    let tempo = tempo.max(20.0);
    let micro = SPLICE_FADE * tempo / 60.0;
    let dur = clip.sample.l.len() as f64 / clip.sample.sr.max(1) as f64;
    let cut_in = clip.offset > 1e-6;
    let used = (clip.offset + clip.len) * 60.0 / tempo * clip.speed as f64;
    let cut_out = clip.loop_on || used < dur - 1e-3;
    let half = clip.len / 2.0;
    (
        clip.fade_in.max(if cut_in { micro.min(half) } else { 0.0 }),
        clip.fade_out
            .max(if cut_out { micro.min(half) } else { 0.0 }),
    )
}

pub const COMPARE_SLOT: usize = 1 << 16;

pub static EQ_TAPS: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

pub fn scope_samples(ins: usize, slot: usize) -> Vec<f32> {
    SCOPES
        .lock()
        .ok()
        .and_then(|v| {
            v.iter()
                .find(|(k, _)| *k == (ins, slot))
                .map(|(_, t)| t.clone())
        })
        .and_then(|t| t.lock().ok().map(|b| b.clone()))
        .unwrap_or_default()
}

pub fn fx_impulse(def: &FxDef, secs: f32, cols: usize) -> Vec<f32> {
    let sr = 48_000u32;
    let n = (secs * sr as f32) as usize;
    let mut fx = FxRt::new(def.clone(), sr);
    let mut l = vec![0.0f32; n];
    for (i, v) in l.iter_mut().take(48).enumerate() {
        *v = 0.8 * (1.0 - i as f32 / 48.0);
    }
    let mut r = l.clone();
    for (a, b) in l.chunks_mut(256).zip(r.chunks_mut(256)) {
        fx.process(a, b, sr as f32, 120.0, None);
    }
    let w = (n / cols.max(1)).max(1);
    (0..cols)
        .map(|c| {
            let part = &l[(c * w).min(n)..((c + 1) * w).min(n)];
            let pk = part
                .iter()
                .zip(&r[(c * w).min(n)..((c + 1) * w).min(n)])
                .fold(0.0f32, |m, (a, b)| m.max(a.abs()).max(b.abs()));
            20.0 * pk.max(1e-5).log10()
        })
        .collect()
}

pub const MASTER_UNITY: f32 = 1.0 / (0.9 * 1.41 * std::f32::consts::FRAC_1_SQRT_2);

#[inline]
pub(super) fn safety_knee(v: f32) -> f32 {
    const T: f32 = 0.944;
    let a = v.abs();
    if a <= T {
        v
    } else {
        v.signum() * (T + (1.0 - T) * ((a - T) / (1.0 - T)).tanh())
    }
}

#[cfg(test)]
pub(super) fn fx_run(def: &FxDef, l: &mut [f32], r: &mut [f32]) {
    let mut fx = FxRt::new(def.clone(), 48_000);
    for (a, b) in l.chunks_mut(256).zip(r.chunks_mut(256)) {
        fx.process(a, b, 48_000.0, 120.0, None);
    }
}

pub fn fx_transfer(def: &FxDef, levels: &[f32]) -> Vec<f32> {
    let sr = 48_000u32;
    levels
        .iter()
        .map(|&db| {
            let mut fx = FxRt::new(def.clone(), sr);
            let a = 10f32.powf(db / 20.0);
            let n = 9600;
            let mut l: Vec<f32> = (0..n)
                .map(|i| (i as f32 * 1000.0 / sr as f32 * std::f32::consts::TAU).sin() * a)
                .collect();
            let mut r = l.clone();
            for (x, y) in l.chunks_mut(256).zip(r.chunks_mut(256)) {
                fx.process(x, y, sr as f32, 120.0, None);
            }
            let pk = l[n / 2..].iter().fold(0.0f32, |m, v| m.max(v.abs()));
            20.0 * pk.max(1e-5).log10()
        })
        .collect()
}

pub fn fx_response(def: &FxDef, freqs: &[f32]) -> Vec<f32> {
    let sr = 48_000u32;
    freqs
        .iter()
        .map(|&f| {
            let mut fx = FxRt::new(def.clone(), sr);
            let n = 4096;
            let mut l: Vec<f32> = (0..n)
                .map(|i| (i as f32 * f / sr as f32 * std::f32::consts::TAU).sin() * 0.25)
                .collect();
            let mut r = l.clone();
            for (a, b) in l.chunks_mut(256).zip(r.chunks_mut(256)) {
                fx.process(a, b, sr as f32, 120.0, None);
            }
            let rms = |x: &[f32]| (x.iter().map(|v| v * v).sum::<f32>() / x.len() as f32).sqrt();
            20.0 * (rms(&l[n / 2..]).max(1e-6) / (0.25 / 2f32.sqrt())).log10()
        })
        .collect()
}

struct InsRt {
    def: InsertDef,
    fx: Vec<FxRt>,
    l: Vec<f32>,
    r: Vec<f32>,
    pre_l: Vec<f32>,
    pre_r: Vec<f32>,
    peak: f32,
    pdc: super::limiter::Lag,
    pdc_n: usize,
}

struct Work {
    live: Vec<f32>,
    done: Vec<bool>,
    key_l: Vec<f32>,
    key_r: Vec<f32>,
    pdc_own: Vec<usize>,
    pdc_recv: Vec<bool>,
    pdc_arr: Vec<usize>,
}

impl Work {
    fn new() -> Self {
        Work {
            live: Vec::with_capacity(SPAN),
            done: Vec::with_capacity(64),
            key_l: vec![0.0; SPAN],
            key_r: vec![0.0; SPAN],
            pdc_own: Vec::with_capacity(128),
            pdc_recv: Vec::with_capacity(128),
            pdc_arr: Vec::with_capacity(128),
        }
    }
}

pub struct Engine {
    offline_render: bool,
    song_frame: i64,
    sf: Option<Arc<SoundFont>>,
    sr: u32,
    chans: Vec<ChanRt>,
    ins: Vec<InsRt>,
    order: Vec<usize>,
    proj: Arc<Project>,
    playing: bool,
    beat: f64,
    tempo: f64,
    length: f64,
    looped: Option<(f64, f64)>,
    master: (f32, f32),
    audition: Vec<(usize, u8, f32)>,
    preview: Option<(Arc<super::model::Sample>, f64, bool)>,
    metronome: Option<(f64, u32)>,
    click: Option<(u32, f32)>,
    stretch: Vec<Option<ClipRt>>,
    skip_ins: Vec<bool>,
    solo_reach: Vec<bool>,
    armed: Option<usize>,
    rec_peaks: Vec<f32>,
    work: Work,
    loud: super::mastering::LiveLoud,
    rec_acc: (f32, usize),
    rec: Rec,
    rec_group: u64,
    inbox: VecDeque<f32>,
    input_ok: bool,
    pool: super::pool::Pool,
    raw: bool,
    song_now: f64,
}

enum Rec {
    Off,
    Count {
        left: usize,
        at: f64,
        unit: f64,
        per: u32,
        done: usize,
    },
    On {
        at: f64,
        buf: Vec<f32>,
        pass: u32,
    },
}

struct ClipRt {
    ptr: usize,
    sr: u32,
    spec: super::stretch::Spec,
    player: super::stretch::Player,
}

const BLOCK: usize = 64;
pub(super) const SPAN: usize = 256;

fn solo_reach(ins: &[InsertDef]) -> Vec<bool> {
    let mut on: Vec<bool> = ins.iter().map(|d| d.solo).collect();
    if !on.iter().skip(1).any(|x| *x) {
        return on;
    }
    loop {
        let mut grew = false;
        for (i, d) in ins.iter().enumerate().skip(1) {
            if !on[i]
                && d.sends
                    .iter()
                    .any(|&(to, l)| l > 0.0 && on.get(to).copied().unwrap_or(false))
            {
                on[i] = true;
                grew = true;
            }
        }
        if !grew {
            return on;
        }
    }
}

fn order(ins: &[InsertDef]) -> Vec<usize> {
    let n = ins.len();
    let mut indeg = vec![0usize; n];
    for (i, d) in ins.iter().enumerate().skip(1) {
        for &(to, _) in &d.sends {
            if to != i && to > 0 && to < n {
                indeg[to] += 1;
            }
        }
    }
    let mut out = Vec::with_capacity(n);
    let mut ready: Vec<usize> = (1..n).filter(|&i| indeg[i] == 0).collect();
    let mut done = vec![false; n];
    while let Some(i) = ready.pop() {
        if done[i] {
            continue;
        }
        done[i] = true;
        out.push(i);
        for &(to, _) in &ins[i].sends {
            if to > 0 && to < n && to != i && !done[to] {
                indeg[to] = indeg[to].saturating_sub(1);
                if indeg[to] == 0 {
                    ready.push(to);
                }
            }
        }
    }
    out.extend((1..n).filter(|&i| !done[i]));
    out
}

impl Engine {
    pub fn new(sf: Option<Arc<SoundFont>>, sr: u32) -> Engine {
        let empty = Arc::new(Project {
            tempo: 120.0,
            meter: (4, 4),
            length: 0.0,
            chans: Vec::new(),
            notes: Vec::new(),
            props: Vec::new(),
            inserts: vec![InsertDef {
                to_master: false,
                ..Default::default()
            }],
            audio: Vec::new(),
            autos: Vec::new(),
            meters: Vec::new(),
            bars: Vec::new(),
        });
        let mut e = Engine {
            offline_render: false,
            song_frame: 0,
            sf,
            sr,
            chans: Vec::new(),
            ins: Vec::new(),
            order: Vec::new(),
            proj: empty.clone(),
            playing: false,
            beat: 0.0,
            tempo: 120.0,
            length: 0.0,
            looped: None,
            master: (0.0, 0.0),
            audition: Vec::new(),
            preview: None,
            metronome: None,
            click: None,
            stretch: Vec::new(),
            skip_ins: Vec::new(),
            solo_reach: Vec::new(),
            armed: None,
            rec_peaks: Vec::new(),
            work: Work::new(),
            loud: super::mastering::LiveLoud::new(sr),
            rec_acc: (0.0, 0),
            rec: Rec::Off,
            rec_group: 0,
            inbox: VecDeque::with_capacity(SPAN),
            input_ok: false,
            pool: super::pool::Pool::for_machine(),
            raw: false,
            song_now: f64::NAN,
        };
        e.load(empty);
        e
    }

    pub(super) fn offline(sf: Option<Arc<SoundFont>>, sr: u32) -> Engine {
        let mut e = Engine::new(sf, sr);
        e.offline_render = true;
        e.pool = super::pool::Pool::offline_for_machine();
        e
    }

    fn set_threads(&mut self, n: u32) {
        self.pool = super::pool::Pool::with(n);
    }

    fn load(&mut self, p: Arc<Project>) {
        self.load_with(p, Vec::new());
    }

    fn load_offline(&mut self, project: Arc<Project>) -> Result<(), String> {
        self.load(project);
        for (i, ch) in self.chans.iter().enumerate() {
            if ch.def.mute || ch.notes.is_empty() {
                continue;
            }
            if matches!(&ch.def.generator, Gen::Faust(id, _) if id == "sirin")
                && matches!(ch.generator, GenRt::Silent)
            {
                return Err(format!(
                    "Канал {} · проверь ресурсы Сайрена и повтори импорт",
                    i + 1
                ));
            }
            if let Gen::MissingSample(name) = &ch.def.generator {
                return Err(if name.is_empty() {
                    format!("Канал {} · выбери файл сэмплера", i + 1)
                } else {
                    format!("Канал {} · не удалось прочитать сэмпл «{name}»", i + 1)
                });
            }
            if let Gen::MissingVst(name) = &ch.def.generator {
                return Err(format!("Канал {} · не найден VST3 «{name}»", i + 1));
            }
            if let Gen::Vst3(path, ..) = &ch.def.generator
                && !matches!(ch.generator, GenRt::Vst(_))
            {
                return Err(format!("Канал {} · ошибка загрузки VST3 {path}", i + 1));
            }
        }
        for (i, ins) in self.ins.iter_mut().enumerate() {
            if ins.def.mute || self.skip_ins.get(i) == Some(&true) {
                continue;
            }
            for (j, fx) in ins.fx.iter_mut().enumerate() {
                let FxSt::Vst(cell, ..) = &mut fx.st else {
                    continue;
                };
                if !fx.def.on {
                    continue;
                }
                if fx.def.mix <= 0.
                    && !self
                        .proj
                        .autos
                        .iter()
                        .any(|a| a.target == Target::FxMix(i, j))
                {
                    continue;
                }
                let slot = format!("VST3 · вставка {i}, слот {}", j + 1);
                let v = fx.def.vst.as_ref().ok_or_else(|| {
                    format!(
                        "{slot} · не найден пакет «{}»",
                        fx.def.missing_vst.as_deref().unwrap_or("?")
                    )
                })?;
                let mut pl =
                    super::vst3::Plugin::load(std::path::Path::new(&v.path), self.sr, 1024)
                        .map_err(|err| format!("{slot} · {} · {err}", v.path))?;
                pl.set_state(&v.state.0, &v.state.1);
                pl.set_params(&v.params);
                *cell.lock().map_err(|_| format!("{slot} · сбой слота"))? = Some(Box::new(pl));
            }
        }
        Ok(())
    }

    fn sigs(&self) -> Vec<String> {
        self.chans.iter().map(|c| c.sig.clone()).collect()
    }

    fn load_with(&mut self, p: Arc<Project>, mut ready: Vec<(usize, String, GenRt)>) {
        let sr = self.sr;
        let mut old: Vec<Option<ChanRt>> = std::mem::take(&mut self.chans)
            .into_iter()
            .map(Some)
            .collect();
        let mut chans = Vec::with_capacity(p.chans.len());
        for (i, d) in p.chans.iter().enumerate() {
            let sig = d.generator.sig();
            let reuse = old.get_mut(i).and_then(|o| o.take_if(|c| c.sig == sig));
            let mut c = match reuse {
                Some(mut c) => {
                    if let (GenRt::Voice(voice), Gen::Faust(_, params)) =
                        (&mut c.generator, &d.generator)
                    {
                        voice.set_params(params);
                    }
                    if let (GenRt::Vst(pl), Gen::Vst3(_, _, params)) =
                        (&mut c.generator, &d.generator)
                    {
                        pl.set_params(params);
                    }
                    c.def = d.clone();
                    c
                }
                None => ChanRt {
                    sig: sig.clone(),
                    def: d.clone(),
                    generator: match ready.iter().position(|(at, s, _)| *at == i && *s == sig) {
                        Some(k) => ready.swap_remove(k).2,
                        None => GenRt::new(&d.generator, self.sf.as_ref(), sr),
                    },
                    notes: Vec::new(),
                    props: Vec::new(),
                    longest_note: 0.0,
                    cur: 0,
                    active: Vec::new(),
                    l: vec![0.0; SPAN],
                    r: vec![0.0; SPAN],
                    peak: 0.0,
                    ev: Vec::with_capacity(64),
                },
            };
            if let GenRt::Voice(v) = &mut c.generator {
                v.channel = i;
            }
            c.notes = p.notes.get(i).cloned().unwrap_or_default();
            c.props = p
                .props
                .get(i)
                .filter(|x| x.len() == c.notes.len())
                .cloned()
                .unwrap_or_default();
            c.longest_note = c.notes.iter().map(|n| n.1.max(0.02)).fold(0.0, f64::max);
            c.cur = c.notes.partition_point(|n| n.0 < self.beat);
            chans.push(c);
        }
        self.chans = chans;
        let mut old_ins: Vec<Option<InsRt>> = std::mem::take(&mut self.ins)
            .into_iter()
            .map(Some)
            .collect();
        self.ins = p
            .inserts
            .iter()
            .enumerate()
            .map(|(i, d)| {
                let prev = old_ins.get_mut(i).and_then(|o| o.take());
                Self::ins_rt(prev, d.clone(), sr, !self.offline_render)
            })
            .collect();
        self.order = order(&p.inserts);
        self.solo_reach = solo_reach(&p.inserts);
        self.tempo = p.tempo.max(20.0);
        self.length = p.length;
        self.proj = p;
        self.publish_scopes();
    }

    fn publish_scopes(&self) {
        let taps: Vec<ScopeTap> = self
            .ins
            .iter()
            .enumerate()
            .flat_map(|(i, x)| {
                x.fx.iter().enumerate().flat_map(move |(k, f)| match &f.st {
                    FxSt::Scope(t, t2) => {
                        vec![((i, k), t.clone()), ((i, k + COMPARE_SLOT), t2.clone())]
                    }
                    FxSt::Eq(_, t) => vec![((i, k), t.clone())],
                    FxSt::Clipper(c) => vec![((i, k), c.tap.clone())],
                    _ => Vec::new(),
                })
            })
            .collect();
        if let Ok(mut g) = SCOPES.lock() {
            *g = taps;
        }
    }

    fn ins_rt(prev: Option<InsRt>, d: InsertDef, sr: u32, live: bool) -> InsRt {
        let mut prev = prev;
        let (pdc, pdc_n) = prev
            .as_mut()
            .map(|p| (std::mem::take(&mut p.pdc), p.pdc_n))
            .unwrap_or_default();
        let mut old_fx: Vec<Option<FxRt>> = prev
            .map(|p| p.fx.into_iter().map(Some).collect())
            .unwrap_or_default();
        let fx =
            d.fx.iter()
                .enumerate()
                .map(|(k, f)| {
                    match old_fx.get_mut(k).and_then(|o| {
                        o.take_if(|x| {
                            x.def.kind == f.kind
                                && x.def.vst.as_ref().map(|v| (&v.path, &v.state))
                                    == f.vst.as_ref().map(|v| (&v.path, &v.state))
                        })
                    }) {
                        Some(mut x) => {
                            x.adopt(f.clone(), sr);
                            x
                        }
                        None => FxRt::create(f.clone(), sr, live),
                    }
                })
                .collect();
        InsRt {
            def: d,
            fx,
            l: vec![0.0; SPAN],
            r: vec![0.0; SPAN],
            pre_l: vec![0.0; SPAN],
            pre_r: vec![0.0; SPAN],
            peak: 0.0,
            pdc,
            pdc_n,
        }
    }

    fn seek(&mut self, beat: f64) {
        self.beat = beat.max(0.0);
        self.song_frame = if self.proj.has_tempo_map()
            && (self
                .chans
                .iter()
                .any(|c| matches!(c.generator, GenRt::Vst(_)))
                || self
                    .ins
                    .iter()
                    .any(|ins| ins.fx.iter().any(|fx| matches!(fx.st, FxSt::Vst(..)))))
        {
            (self.proj.seconds_at(self.beat) * self.sr as f64).round() as i64
        } else {
            (self.beat * 60.0 / self.tempo.max(20.) * self.sr as f64).round() as i64
        };
        for c in &mut self.chans {
            c.generator.all_off();
            c.active.clear();
            c.cur = c.notes.partition_point(|n| n.0 < self.beat);
            if c.def.mute || c.cur == 0 {
                continue;
            }
            let first = c.notes[..c.cur].partition_point(|n| n.0 < self.beat - c.longest_note);
            let mut held = [None; 128];
            for &(start, duration, key, vel) in &c.notes[first..c.cur] {
                let end = start + duration.max(0.02);
                if end > self.beat {
                    held[key as usize] = Some((vel, end));
                }
            }
            for (key, note) in held.into_iter().enumerate() {
                if let Some((vel, end)) = note {
                    c.generator.on(key as u8, vel);
                    c.active.push((key as u8, end));
                }
            }
        }
    }

    fn note_on(&mut self, i: usize, key: u8, vel: u8, off: f64, at: usize, x: super::model::NoteX) {
        let cut = self.chans[i].def.cut;
        if cut > 0 {
            for (j, c) in self.chans.iter_mut().enumerate() {
                if c.def.cut_by == cut && (j != i || c.def.cut == cut) {
                    c.ev.push((at, Ev::Cut));
                    c.active.clear();
                }
            }
        }
        let c = &mut self.chans[i];
        if matches!(key, 42 | 44) {
            c.active.retain(|(k, _)| *k != 46);
        }
        c.ev.push((at, Ev::On(key, vel, x)));
        c.active.push((key, off));
    }

    fn automate(&mut self) {
        let beat = self.beat;
        let p = self.proj.clone();
        for a in &p.autos {
            let Some(v) = a.at(beat) else { continue };
            match a.target {
                Target::Tempo => {}
                Target::ChanVol(i) => {
                    if let Some(c) = self.chans.get_mut(i) {
                        c.def.vol = v;
                    }
                }
                Target::ChanPan(i) => {
                    if let Some(c) = self.chans.get_mut(i) {
                        c.def.pan = v * 2.0 - 1.0;
                    }
                }
                Target::InsVol(i) => {
                    if let Some(x) = self.ins.get_mut(i) {
                        x.def.vol = v;
                    }
                }
                Target::InsPan(i) => {
                    if let Some(x) = self.ins.get_mut(i) {
                        x.def.pan = v * 2.0 - 1.0;
                    }
                }
                Target::FxMix(i, s) => {
                    if let Some(f) = self.ins.get_mut(i).and_then(|x| x.fx.get_mut(s)) {
                        f.def.mix = v;
                    }
                }
                Target::FxParam(i, s, k) => {
                    if let Some(f) = self.ins.get_mut(i).and_then(|x| x.fx.get_mut(s))
                        && let Some(spec) = super::model::fx_params(f.def.kind).get(k)
                    {
                        f.def.p[k] = if spec.log {
                            spec.min * (spec.max / spec.min).powf(v)
                        } else {
                            spec.min + (spec.max - spec.min) * v
                        };
                    }
                }
                Target::DeviceParam(i, ref id, ref key) => {
                    if let Some(ChanRt {
                        generator: GenRt::Voice(voice),
                        ..
                    }) = self.chans.get_mut(i)
                    {
                        voice.automate(id, key, v);
                    }
                }
            }
        }
    }

    pub fn chunk(&mut self, frames: usize, out_l: &mut [f32], out_r: &mut [f32]) {
        super::pool::no_denormals();
        let mut done = 0;
        while done < frames {
            if let Some((n, unit, per, already)) = self.count_slice((frames - done).min(SPAN)) {
                let next = done + n;
                self.chunk_linear(
                    n,
                    &mut out_l[done..next],
                    &mut out_r[done..next],
                    f64::INFINITY,
                );
                self.count_click(
                    already,
                    n,
                    unit,
                    per,
                    &mut out_l[done..next],
                    &mut out_r[done..next],
                );
                self.advance_count(n);
                done = next;
                continue;
            }
            let mut count = (frames - done).min(SPAN);
            let mut limit = f64::INFINITY;
            let mut wrap = None;
            if self.playing
                && let Some((a, b)) = self.looped.filter(|(a, b)| b > a)
            {
                if self.beat >= b {
                    self.seek(a);
                }
                let to_boundary = ((b - self.beat) * 60.0 * f64::from(self.sr) / self.tempo)
                    .round()
                    .max(1.0);
                if to_boundary <= count as f64 {
                    count = to_boundary as usize;
                    limit = b;
                    wrap = Some(a);
                }
            }
            let next = done + count;
            self.chunk_linear(count, &mut out_l[done..next], &mut out_r[done..next], limit);
            if let Some(beat) = wrap {
                self.loop_take(beat);
                self.seek(beat);
            } else if self.playing
                && self.looped.is_none()
                && self.length > 0.0
                && self.beat >= self.length + 4.0
            {
                self.playing = false;
                self.seek(0.0);
            }
            done = next;
        }
    }

    fn chunk_linear(&mut self, frames: usize, out_l: &mut [f32], out_r: &mut [f32], limit: f64) {
        for channel in &mut self.chans {
            if let GenRt::Voice(voice) = &mut channel.generator {
                voice.reset_automation();
            }
        }
        if self.playing && self.proj.has_tempo_map() {
            self.tempo = self.proj.tempo_at(self.beat);
        }
        let sr = self.sr as f32;
        let beats = frames as f64 * self.tempo / 60.0 / self.sr as f64;
        let start_beat = self.beat;
        let was_playing = self.playing;
        let armed = self.armed;
        let mut live = std::mem::take(&mut self.work.live);
        self.pull(frames, &mut live);
        for c in &mut self.chans {
            c.ev.clear();
        }
        if self.playing {
            let end = (self.beat + beats).min(limit);
            if !self.proj.autos.is_empty() {
                self.automate();
            }
            let per_beat = 60.0 / self.tempo * f64::from(self.sr);
            let at =
                |b: f64| (((b - start_beat) * per_beat).round().max(0.0) as usize).min(frames - 1);
            for i in 0..self.chans.len() {
                let c = &mut self.chans[i];
                let mut k = 0;
                while k < c.active.len() {
                    if c.active[k].1 >= 0.0 && c.active[k].1 < end {
                        let key = c.active[k].0;
                        c.ev.push((at(c.active[k].1), Ev::Off(key)));
                        c.active.swap_remove(k);
                    } else {
                        k += 1;
                    }
                }
                while self.chans[i].cur < self.chans[i].notes.len()
                    && self.chans[i].notes[self.chans[i].cur].0 < end
                {
                    let (st, du, key, vel) = self.chans[i].notes[self.chans[i].cur];
                    let x = self.chans[i]
                        .props
                        .get(self.chans[i].cur)
                        .copied()
                        .unwrap_or_default();
                    self.chans[i].cur += 1;
                    if !self.chans[i].def.mute {
                        self.note_on(i, key, vel, st + du.max(0.02), at(st), x);
                    }
                }
            }
            for c in &mut self.chans {
                c.ev.sort_by_key(|(at, e)| (*at, e.rank()));
            }
            self.beat = end;
        }
        let dt = frames as f32 / sr;
        let mut i = 0;
        while i < self.audition.len() {
            self.audition[i].2 -= dt;
            if self.audition[i].2 <= 0.0 {
                let (c, k, _) = self.audition.swap_remove(i);
                if let Some(ch) = self.chans.get_mut(c) {
                    ch.generator.off(k);
                    ch.active.retain(|a| !(a.0 == k && a.1 == -1.0));
                }
            } else {
                i += 1;
            }
        }
        for x in &mut self.ins {
            x.l[..frames].fill(0.0);
            x.r[..frames].fill(0.0);
        }
        let solo = self.chans.iter().any(|c| c.def.solo);
        let n_ins = self.ins.len();
        let clock = super::vst3::Transport::at(
            &self.proj,
            self.sr,
            self.song_frame,
            start_beat,
            self.tempo,
            was_playing,
        );
        if was_playing {
            self.song_frame += frames as i64;
        }
        for x in &mut self.ins {
            for fx in &mut x.fx {
                if let FxSt::Vst(cell, ..) = &fx.st
                    && let Ok(mut guard) = cell.try_lock()
                    && let Some(pl) = guard.as_mut()
                {
                    pl.transport = Some(clock);
                }
            }
        }
        for c in self.chans.iter_mut() {
            if let GenRt::Vst(pl) = &mut c.generator {
                pl.transport = Some(clock);
            }
            if let GenRt::Voice(voice) = &mut c.generator {
                voice.set_transport(self.tempo as f32, start_beat);
            }
        }
        #[cfg(test)]
        let gen_t = std::time::Instant::now();
        {
            let n = self.chans.len();
            let chans = super::pool::Disjoint::new(&mut self.chans);
            self.pool.run(n, &|i| {
                let ChanRt {
                    generator,
                    l,
                    r,
                    ev,
                    ..
                } = unsafe { chans.get(i) };
                #[cfg(test)]
                let t = std::time::Instant::now();
                let mut pos = 0;
                for &(at, e) in ev.iter() {
                    if at > pos {
                        generator.render(&mut l[pos..at], &mut r[pos..at]);
                        pos = at;
                    }
                    match e {
                        Ev::Off(key) => generator.off(key),
                        Ev::Cut => generator.cut(),
                        Ev::On(key, vel, x) => generator.on_x(key, vel, &x),
                    }
                }
                if pos < frames {
                    generator.render(&mut l[pos..frames], &mut r[pos..frames]);
                }
                #[cfg(test)]
                if let Some(c) = bench::CHAN_NS.get(i) {
                    c.fetch_add(t.elapsed().as_nanos() as u64, Ordering::Relaxed);
                }
            });
        }
        #[cfg(test)]
        bench::GEN_NS.fetch_add(gen_t.elapsed().as_nanos() as u64, Ordering::Relaxed);
        for (ci, c) in self.chans.iter_mut().enumerate() {
            if armed == Some(ci) {
                for k in 0..frames {
                    c.l[k] += live[k];
                    c.r[k] += live[k];
                }
            }
            let audible = !c.def.mute && (!solo || c.def.solo);
            let p = (c.def.pan.clamp(-1.0, 1.0) + 1.0) * std::f32::consts::FRAC_PI_4;
            let (gl, gr) = (p.cos() * c.def.vol * 1.41, p.sin() * c.def.vol * 1.41);
            let to = if c.def.insert < n_ins {
                c.def.insert
            } else {
                0
            };
            let mut peak = 0.0f32;
            let dst = &mut self.ins[to];
            for k in 0..frames {
                let (a, b) = (c.l[k] * gl, c.r[k] * gr);
                peak = peak.max(a.abs()).max(b.abs());
                if audible {
                    dst.l[k] += a;
                    dst.r[k] += b;
                }
            }
            c.peak = if audible { c.peak.max(peak) } else { 0.0 };
        }
        if self.playing {
            self.mix_audio(frames, start_beat, beats, limit, n_ins);
        }
        self.song_now = if self.playing { start_beat } else { f64::NAN };
        let ins_solo = self.ins.iter().skip(1).any(|x| x.def.solo);
        self.update_pdc();
        let order = std::mem::take(&mut self.order);
        let mut done = std::mem::take(&mut self.work.done);
        done.clear();
        done.resize(n_ins, false);
        for &i in &order {
            done[i] = true;
            {
                let x = &mut self.ins[i];
                x.pre_l[..frames].copy_from_slice(&x.l[..frames]);
                x.pre_r[..frames].copy_from_slice(&x.r[..frames]);
            }
            if !self.skip_ins.get(i).copied().unwrap_or(false) {
                self.process_insert(i, frames);
            }
            {
                let x = &mut self.ins[i];
                if x.pdc_n > 0 || !x.pdc.is_empty() {
                    let n = x.pdc_n;
                    for k in 0..frames {
                        let (a, b) = x.pdc.tick(x.l[k], x.r[k], n);
                        x.l[k] = a;
                        x.r[k] = b;
                    }
                }
            }
            let x = &self.ins[i];
            let audible =
                !x.def.mute && (!ins_solo || self.solo_reach.get(i).copied().unwrap_or(x.def.solo));
            let p = (x.def.pan.clamp(-1.0, 1.0) + 1.0) * std::f32::consts::FRAC_PI_4;
            let (gl, gr) = (p.cos() * x.def.vol * 1.41, p.sin() * x.def.vol * 1.41);
            let mut buf_l = [0f32; SPAN];
            let mut buf_r = [0f32; SPAN];
            let any_pre = !x.def.pre.is_empty();
            let mut pre_l = [0f32; SPAN];
            let mut pre_r = [0f32; SPAN];
            if any_pre {
                pre_l[..frames].copy_from_slice(&x.l[..frames]);
                pre_r[..frames].copy_from_slice(&x.r[..frames]);
            }
            let mut peak = 0.0f32;
            for k in 0..frames {
                buf_l[k] = x.l[k] * gl;
                buf_r[k] = x.r[k] * gr;
                peak = peak.max(buf_l[k].abs()).max(buf_r[k].abs());
            }
            let to_master = x.def.to_master;
            self.ins[i].peak = if audible {
                self.ins[i].peak.max(peak)
            } else {
                0.0
            };
            if !audible {
                continue;
            }
            if to_master {
                let m = &mut self.ins[0];
                for k in 0..frames {
                    m.l[k] += buf_l[k];
                    m.r[k] += buf_r[k];
                }
            }
            for si in 0..self.ins[i].def.sends.len() {
                let (to, lvl) = self.ins[i].def.sends[si];
                if to == 0 || to >= n_ins || done[to] || lvl <= 0.0 {
                    continue;
                }
                let pre = any_pre && self.ins[i].def.pre.contains(&to);
                let (src_l, src_r) = if pre {
                    (&pre_l, &pre_r)
                } else {
                    (&buf_l, &buf_r)
                };
                let d = &mut self.ins[to];
                for k in 0..frames {
                    d.l[k] += src_l[k] * lvl;
                    d.r[k] += src_r[k] * lvl;
                }
            }
        }
        self.order = order;
        self.work.done = done;
        self.process_insert(0, frames);
        let m = &self.ins[0];
        let p = (m.def.pan.clamp(-1.0, 1.0) + 1.0) * std::f32::consts::FRAC_PI_4;
        let (gl, gr) = (p.cos() * m.def.vol * 1.41, p.sin() * m.def.vol * 1.41);
        let (mut ml, mut mr) = (0.0f32, 0.0f32);
        for k in 0..frames {
            if self.raw {
                out_l[k] = m.l[k];
                out_r[k] = m.r[k];
            } else {
                out_l[k] = safety_knee(m.l[k] * gl * 0.9);
                out_r[k] = safety_knee(m.r[k] * gr * 0.9);
            }
            ml = ml.max(out_l[k].abs());
            mr = mr.max(out_r[k].abs());
        }
        self.ins[0].peak = self.ins[0].peak.max(ml.max(mr));
        self.master = (self.master.0.max(ml), self.master.1.max(mr));
        if self.loud.sr() != self.sr {
            self.loud = super::mastering::LiveLoud::new(self.sr);
        }
        self.loud.feed(&out_l[..frames], &out_r[..frames]);
        if was_playing {
            self.monitor_click(
                start_beat,
                beats,
                &mut out_l[..frames],
                &mut out_r[..frames],
            );
        }
        self.monitor_sample(&mut out_l[..frames], &mut out_r[..frames]);
        let too_long =
            matches!(&self.rec, Rec::On { buf, .. } if buf.len() >= self.sr as usize * 60 * 30);
        if too_long {
            self.finish_take();
        }
        self.work.live = live;
    }

    fn mix_audio(&mut self, frames: usize, start_beat: f64, beats: f64, limit: f64, n_ins: usize) {
        let proj = self.proj.clone();
        let audio = &proj.audio;
        if self.stretch.len() != audio.len() {
            self.stretch.resize_with(audio.len(), || None);
        }
        let tempo = self.tempo;
        let sr = self.sr;
        for (i, clip) in audio.iter().enumerate() {
            let mut spec = super::stretch::spec(
                clip.offset,
                clip.speed,
                clip.pitch,
                (clip.loop_on, clip.loop_a, clip.loop_b),
                tempo,
                clip.len,
                &clip.warps,
            );
            spec.tonal = clip.tonal;
            let ptr = Arc::as_ptr(&clip.sample) as usize;
            let stale = self.stretch[i]
                .as_ref()
                .is_none_or(|play| play.ptr != ptr || play.sr != sr || play.spec != spec);
            if stale {
                self.stretch[i] = Some(ClipRt {
                    ptr,
                    sr,
                    spec: spec.clone(),
                    player: super::stretch::Player::new(clip.sample.clone(), sr, spec),
                });
            }
        }
        for (i, clip) in audio.iter().enumerate() {
            let end = clip.start + clip.len;
            if start_beat + beats < clip.start || start_beat >= end {
                continue;
            }
            let to = if clip.insert < n_ins { clip.insert } else { 0 };
            let pan = (clip.pan + 1.0) * std::f32::consts::FRAC_PI_4;
            let (left, right) = (
                pan.cos() * clip.gain * std::f32::consts::SQRT_2,
                pan.sin() * clip.gain * std::f32::consts::SQRT_2,
            );
            let (fade_in, fade_out) = edge_fades(clip, tempo);
            let dst = &mut self.ins[to];
            if let Some(play) = self.stretch[i].as_mut() {
                for k in 0..frames {
                    let beat = start_beat + beats * k as f64 / frames as f64;
                    if beat < clip.start || beat >= end || beat >= limit {
                        continue;
                    }
                    let index = ((beat - clip.start) * 60.0 / tempo * sr as f64)
                        .floor()
                        .max(0.0) as usize;
                    let (l, r) = play.player.at(index);
                    let in_gain = if fade_in > 0.0 {
                        ((beat - clip.start) / fade_in).min(1.0)
                    } else {
                        1.0
                    };
                    let out_gain = if fade_out > 0.0 {
                        ((end - beat) / fade_out).min(1.0)
                    } else {
                        1.0
                    };
                    let fade = (in_gain * out_gain) as f32;
                    dst.l[k] += l * left * fade;
                    dst.r[k] += r * right * fade;
                }
            }
        }
    }

    fn monitor_sample(&mut self, left: &mut [f32], right: &mut [f32]) {
        let Some((audio, at, exclusive)) = &mut self.preview else {
            return;
        };
        if *exclusive {
            left.fill(0.0);
            right.fill(0.0);
        }
        let step = audio.sr as f64 / self.sr as f64;
        let end = audio.l.len().min(audio.sr as usize * 12);
        for (l, r) in left.iter_mut().zip(right) {
            let i = *at as usize;
            if i >= end {
                self.preview = None;
                break;
            }
            let j = (i + 1).min(end - 1);
            let frac = (*at - i as f64) as f32;
            let sample = |v: &[f32]| v[i] + (v[j] - v[i]) * frac;
            let fade = ((end - i) as f32 / (audio.sr as f32 * 0.01)).min(1.0);
            *l = (*l + sample(&audio.l) * 0.32 * fade).clamp(-1.0, 1.0);
            *r = (*r + sample(&audio.r) * 0.32 * fade).clamp(-1.0, 1.0);
            *at += step;
        }
    }

    fn monitor_click(&mut self, start: f64, span: f64, left: &mut [f32], right: &mut [f32]) {
        let Some((unit, per_bar)) = self.metronome else {
            return;
        };
        let pulse = (start / unit).ceil();
        let beat = pulse * unit;
        let onset = if beat < start + span && beat < self.length {
            (((beat - start) / span * left.len() as f64).floor().max(0.0) as usize)
                .min(left.len().saturating_sub(1))
        } else {
            usize::MAX
        };
        let samples = (self.sr / 40).max(1);
        for (i, (l, r)) in left.iter_mut().zip(right).enumerate() {
            if i == onset {
                let accent = if self.proj.bars.is_empty() {
                    (pulse as u64).is_multiple_of(u64::from(per_bar))
                } else {
                    let i = self.proj.bars.partition_point(|b| *b < beat - 1e-6);
                    self.proj
                        .bars
                        .get(i)
                        .is_some_and(|b| (b - beat).abs() < 1e-6)
                };
                self.click = Some((0, if accent { 1600.0 } else { 1050.0 }));
            }
            if let Some((age, hz)) = self.click {
                let gain = (1.0 - age as f32 / samples as f32).powi(3) * 0.10;
                let phase = std::f32::consts::TAU * age as f32 * hz / self.sr as f32;
                let x = phase.sin() * gain;
                *l = (*l + x).clamp(-1.0, 1.0);
                *r = (*r + x).clamp(-1.0, 1.0);
                self.click = (age + 1 < samples).then_some((age + 1, hz));
            }
        }
    }

    fn pull(&mut self, frames: usize, live: &mut Vec<f32>) {
        live.clear();
        for _ in 0..frames {
            live.push(self.inbox.pop_front().unwrap_or(0.0));
        }
        if let Rec::On { buf, .. } = &mut self.rec {
            if buf.is_empty() {
                self.rec_peaks.clear();
                self.rec_acc = (0.0, 0);
            }
            buf.extend_from_slice(live);
            let win = (self.sr as usize / 50).max(1);
            for x in live.iter() {
                self.rec_acc.0 = self.rec_acc.0.max(x.abs());
                self.rec_acc.1 += 1;
                if self.rec_acc.1 >= win {
                    self.rec_peaks.push(self.rec_acc.0);
                    self.rec_acc = (0.0, 0);
                }
            }
        }
    }

    fn feed(&mut self, samples: &[f32]) {
        self.inbox.extend(samples);
    }

    fn count_slice(&self, room: usize) -> Option<(usize, f64, u32, usize)> {
        let Rec::Count {
            left,
            unit,
            per,
            done,
            ..
        } = self.rec
        else {
            return None;
        };
        if room == 0 || left == 0 {
            return None;
        }
        Some((left.min(room), unit, per, done))
    }

    fn advance_count(&mut self, n: usize) {
        let Rec::Count {
            mut left,
            at,
            unit,
            per,
            mut done,
        } = self.rec
        else {
            return;
        };
        let n = n.min(left);
        left -= n;
        done += n;
        if left == 0 {
            self.rec = Rec::On {
                at,
                buf: Vec::new(),
                pass: 0,
            };
            self.seek(at);
            self.playing = true;
        } else {
            self.rec = Rec::Count {
                left,
                at,
                unit,
                per,
                done,
            };
        }
    }

    fn count_click(
        &mut self,
        already: usize,
        frames: usize,
        unit: f64,
        per: u32,
        left: &mut [f32],
        right: &mut [f32],
    ) {
        let start = already as f64 / f64::from(self.sr) * self.tempo / 60.0;
        let span = frames as f64 / f64::from(self.sr) * self.tempo / 60.0;
        let (meter, length) = (self.metronome, self.length);
        self.metronome = Some((unit.max(0.25), per.max(1)));
        self.length = start + span + unit + 1.0;
        self.monitor_click(start, span, left, right);
        self.metronome = meter;
        self.length = length;
    }

    fn finish_take(&mut self) {
        match std::mem::replace(&mut self.rec, Rec::Off) {
            Rec::On { at, buf, pass } if !buf.is_empty() => self.push_take(at, buf, pass),
            _ => {}
        }
    }

    fn push_take(&mut self, at: f64, buf: Vec<f32>, pass: u32) {
        if let Some(channel) = self.armed {
            TAKE.lock().unwrap().push_back(Take {
                channel,
                start: at,
                sr: self.sr,
                samples: buf,
                group: self.rec_group,
                pass,
            });
        }
    }

    fn loop_take(&mut self, start: f64) {
        let Rec::On { at, buf, pass } = &mut self.rec else {
            return;
        };
        let done = std::mem::take(buf);
        let (from, n) = (*at, *pass);
        *at = start;
        *pass += 1;
        if done.len() > self.sr as usize / 4 {
            self.push_take(from, done, n);
        }
    }

    fn update_pdc(&mut self) {
        let n = self.ins.len();
        if n < 2 {
            return;
        }
        let sr = self.sr;
        let mut own = std::mem::take(&mut self.work.pdc_own);
        let mut receives = std::mem::take(&mut self.work.pdc_recv);
        let mut arrive = std::mem::take(&mut self.work.pdc_arr);
        own.clear();
        own.extend(
            self.ins
                .iter()
                .map(|x| x.fx.iter().map(|f| f.latency(sr)).sum::<usize>()),
        );
        receives.clear();
        receives.extend((0..n).map(|r| {
            (1..n).any(|j| j != r && self.ins[j].def.sends.iter().any(|(to, _)| *to == r))
        }));
        arrive.clear();
        arrive.resize(n, 0);
        let mut m = 0usize;
        for _ in 0..6 {
            for i in 1..n {
                arrive[i] = if receives[i] { m } else { 0 } + own[i];
            }
            let next = arrive[1..].iter().copied().max().unwrap_or(0);
            if next == m {
                break;
            }
            m = next;
        }
        for i in 1..n {
            self.ins[i].pdc_n = m.saturating_sub(arrive[i]);
        }
        self.work.pdc_own = own;
        self.work.pdc_recv = receives;
        self.work.pdc_arr = arrive;
    }

    fn process_insert(&mut self, i: usize, frames: usize) {
        let sr = self.sr as f32;
        let tempo = self.tempo;
        for j in 0..self.ins[i].fx.len() {
            let def = &self.ins[i].fx[j].def;
            let slot = match def.kind {
                FxKind::Comp => def.p[5],
                FxKind::Eq => def.p[super::eq::k::SC],
                FxKind::Scope => def.p[0],
                FxKind::Pump => def.p[3],
                FxKind::Vocoder => def.p[0],
                _ => -1.0,
            };
            let k = slot.round();
            let key = k >= 1.0 && (k as usize) != i && (k as usize) < self.ins.len();
            if key {
                let k = k as usize;
                let (src_l, src_r) = (&self.ins[k].pre_l[..frames], &self.ins[k].pre_r[..frames]);
                self.work.key_l[..frames].copy_from_slice(src_l);
                self.work.key_r[..frames].copy_from_slice(src_r);
            }
            let song = self.song_now;
            let x = &mut self.ins[i];
            let keys = key.then(|| (&self.work.key_l[..frames], &self.work.key_r[..frames]));
            x.fx[j].song = song;
            x.fx[j].process(&mut x.l[..frames], &mut x.r[..frames], sr, tempo, keys);
        }
    }

    pub fn command(&mut self, c: Cmd) {
        match c {
            Cmd::Load(p) => self.load(p),
            Cmd::Play(b) => {
                let start = match self.looped {
                    Some((from, to)) if !(from..to).contains(&b) => from,
                    _ => b,
                };
                self.seek(start);
                if !self.playing {
                    self.loud.reset_program();
                }
                self.playing = true;
            }
            Cmd::Stop => {
                self.finish_take();
                self.playing = false;
                self.click = None;
                self.preview = None;
                for c in &mut self.chans {
                    c.generator.all_off();
                    c.active.clear();
                }
            }
            Cmd::Loop(l) => {
                self.looped =
                    l.filter(|(a, b)| a.is_finite() && b.is_finite() && b > a && *a >= 0.0);
                if let Some((from, to)) = self.looped
                    && self.playing
                    && !(from..to).contains(&self.beat)
                {
                    self.seek(from);
                }
            }
            Cmd::VstParams(i, params) => {
                if let Some(ChanRt {
                    generator: GenRt::Vst(pl),
                    ..
                }) = self.chans.get_mut(i)
                {
                    pl.set_params(&params);
                }
            }
            Cmd::FaustParams(i, params) => {
                if let Some(ChanRt {
                    generator: GenRt::Voice(voice),
                    ..
                }) = self.chans.get_mut(i)
                {
                    voice.set_params(&params);
                }
            }
            Cmd::Tempo(t) => self.tempo = t.max(20.0),
            Cmd::Metronome(meter) => {
                self.metronome = meter;
                self.click = None;
            }
            Cmd::Chan(i, vol, pan, mute, solo) => {
                if let Some(c) = self.chans.get_mut(i) {
                    if mute && !c.def.mute {
                        c.generator.all_off();
                        c.active.clear();
                    }
                    c.def.vol = vol;
                    c.def.pan = pan;
                    c.def.mute = mute;
                    c.def.solo = solo;
                }
            }
            Cmd::Insert(i, d) => {
                if i < self.ins.len() {
                    let prev = std::mem::replace(
                        &mut self.ins[i],
                        Self::ins_rt(None, InsertDef::default(), self.sr, true),
                    );
                    self.ins[i] = Self::ins_rt(Some(prev), d, self.sr, true);
                    let defs: Vec<InsertDef> = self.ins.iter().map(|x| x.def.clone()).collect();
                    self.order = order(&defs);
                    self.publish_scopes();
                }
            }
            Cmd::KeyOn(i, key, vel) => {
                if i < self.chans.len() {
                    self.chans[i].generator.on(key, vel);
                    self.chans[i].active.push((key, -2.0));
                }
            }
            Cmd::KeyOff(i, key) => {
                if let Some(c) = self.chans.get_mut(i) {
                    c.generator.off(key);
                    c.active.retain(|a| !(a.0 == key && a.1 == -2.0));
                }
            }
            Cmd::Arm(ch) => {
                let ch = ch.filter(|i| *i < self.chans.len());
                if ch != self.armed {
                    self.finish_take();
                }
                self.armed = ch;
            }
            Cmd::Record {
                at,
                count,
                unit,
                per,
            } => {
                if !matches!(self.rec, Rec::Off) {
                    self.finish_take();
                    return;
                }
                if self.armed.is_none() {
                    return;
                }
                self.rec_group = std::time::SystemTime::now()
                    .duration_since(std::time::UNIX_EPOCH)
                    .map(|d| d.as_millis() as u64)
                    .unwrap_or(self.rec_group + 1)
                    .max(self.rec_group + 1);
                let at = at.max(0.0);
                if count <= 0.0 {
                    self.rec = Rec::On {
                        at,
                        buf: Vec::new(),
                        pass: 0,
                    };
                    if !self.playing {
                        self.seek(at);
                        self.playing = true;
                    }
                } else {
                    let samples = (count * 60.0 * f64::from(self.sr) / self.tempo.max(1.0))
                        .round()
                        .max(1.0) as usize;
                    self.rec = Rec::Count {
                        left: samples,
                        at,
                        unit: unit.max(0.25),
                        per: per.max(1),
                        done: 0,
                    };
                }
            }
            Cmd::RecordStop => self.finish_take(),
            Cmd::Route(_, _) | Cmd::Setup(_) | Cmd::XrunsReset => {}
            Cmd::Audition(i, key, vel) => {
                if i < self.chans.len() {
                    self.chans[i].generator.on(key, vel);
                    self.chans[i].active.push((key, -1.0));
                    self.audition.push((i, key, 0.4));
                }
            }
            Cmd::Preview(sample) => self.preview = sample.map(|audio| (audio, 0.0, false)),
            Cmd::Compare(sample) => self.preview = Some((sample, 0.0, true)),
        }
    }

    fn publish(&mut self, behind: usize) {
        if let Ok(mut s) = STATUS.try_lock() {
            let st = s.get_or_insert_with(Default::default);
            st.ready = true;
            st.playing = self.playing;
            st.beat = if self.playing {
                (self.beat - behind as f64 / f64::from(self.sr) * self.tempo / 60.0).max(0.0)
            } else {
                self.beat
            };
            st.length = self.length;
            st.tempo = self.tempo;
            st.meters.resize(self.chans.len(), 0.0);
            for (m, c) in st.meters.iter_mut().zip(self.chans.iter_mut()) {
                *m = m.max(c.peak);
                c.peak = 0.0;
            }
            st.ins_meters.resize(self.ins.len(), 0.0);
            for (m, x) in st.ins_meters.iter_mut().zip(self.ins.iter_mut()) {
                *m = m.max(x.peak);
                x.peak = 0.0;
            }
            st.master = (
                st.master.0.max(self.master.0),
                st.master.1.max(self.master.1),
            );
            self.master = (0.0, 0.0);
            st.lufs_s = self.loud.short_term();
            st.lufs_m = self.loud.momentary();
            st.program = (
                self.loud.integrated(),
                self.loud.lra(),
                self.loud.program_peak_db(),
            );
            st.true_peak = st.true_peak.max(self.loud.true_peak);
            self.loud.true_peak = 0.0;
            for (i, x) in self.ins.iter_mut().enumerate() {
                for (k, f) in x.fx.iter_mut().enumerate() {
                    if let FxSt::Eq(e, _) = &f.st {
                        let d = e.live_delta();
                        match st.eq_dyn.iter_mut().find(|g| g.0 == i && g.1 == k) {
                            Some(g) => g.2 = d,
                            None => st.eq_dyn.push((i, k, d)),
                        }
                    }
                    if let FxSt::Tune(t) = &f.st {
                        match st.tune.iter_mut().find(|g| g.0 == i && g.1 == k) {
                            Some(g) => g.2 = t.heard,
                            None => st.tune.push((i, k, t.heard)),
                        }
                    }
                    let red = match &mut f.st {
                        FxSt::Comp(c) => Some(std::mem::take(&mut c.reduction)),
                        FxSt::Clipper(c) => Some(std::mem::take(&mut c.gr)),
                        FxSt::Limiter(l) => Some(std::mem::take(&mut l.gr)),
                        _ => None,
                    };
                    if let Some(red) = red {
                        if st.ins_gr.len() <= i {
                            st.ins_gr.resize(i + 1, 0.0);
                        }
                        st.ins_gr[i] = st.ins_gr[i].max(red);
                        match st.gr.iter_mut().find(|g| g.0 == i && g.1 == k) {
                            Some(g) => g.2 = g.2.max(red),
                            None => st.gr.push((i, k, red)),
                        }
                    }
                }
            }
            st.lit.clear();
            for (i, c) in self.chans.iter().enumerate() {
                st.lit.extend(c.active.iter().map(|a| (i, a.0)));
            }
            st.recording = matches!(self.rec, Rec::On { .. });
            match &self.rec {
                Rec::On { at, .. } => {
                    st.rec_at = *at;
                    if st.rec_peaks.len() != self.rec_peaks.len() {
                        st.rec_peaks.clone_from(&self.rec_peaks);
                    }
                }
                _ => st.rec_peaks.clear(),
            }
            st.counting = matches!(self.rec, Rec::Count { .. });
            st.input_ok = self.input_ok;
            st.preview_at = match &self.preview {
                Some((a, at, _)) if !a.l.is_empty() => (*at / a.l.len() as f64).clamp(0.0, 1.0),
                _ => -1.0,
            };
        }
    }
}

fn report_audio(error: cpal::Error) {
    eprintln!("студия: звук: {error}");
}

fn prepare(
    p: &Project,
    have: &[String],
    sf: Option<&Arc<SoundFont>>,
    sr: u32,
) -> Vec<(usize, String, GenRt)> {
    let mut out = Vec::new();
    let (mut l, mut r) = ([0f32; BLOCK], [0f32; BLOCK]);
    for (i, d) in p.chans.iter().enumerate() {
        let sig = d.generator.sig();
        if have.get(i) == Some(&sig) {
            continue;
        }
        let mut g = GenRt::new(&d.generator, sf, sr);
        g.render(&mut l, &mut r);
        out.push((i, sig, g));
    }
    out
}

fn poll_load<T>(flight: &mut Option<Receiver<T>>) -> Result<Option<T>, &'static str> {
    use std::sync::mpsc::TryRecvError;
    let Some(rx) = flight.as_ref() else {
        return Ok(None);
    };
    let result = match rx.try_recv() {
        Ok(ready) => Ok(Some(ready)),
        Err(TryRecvError::Empty) => return Ok(None),
        Err(TryRecvError::Disconnected) => {
            Err("Загрузка инструмента прервалась. Повтори правку или открой пьесу заново.")
        }
    };
    *flight = None;
    result
}

#[cfg(test)]
#[test]
fn lost_loader_releases_queue_and_allows_retry() {
    let (tx, rx) = channel::<usize>();
    let mut flight = Some(rx);
    assert_eq!(poll_load(&mut flight), Ok(None));
    assert!(flight.is_some());
    drop(tx);
    assert!(poll_load(&mut flight).is_err());
    assert!(flight.is_none());
    let (tx, rx) = channel();
    flight = Some(rx);
    tx.send(7).unwrap();
    drop(tx);
    assert_eq!(poll_load(&mut flight), Ok(Some(7)));
    assert!(flight.is_none());
}

fn run(rx: Receiver<Cmd>) -> Result<(), String> {
    use std::sync::atomic::{AtomicU32, AtomicU64};
    use std::sync::mpsc::{RecvTimeoutError, TryRecvError};
    use std::time::Instant;
    let sf = load_soundfont().map_err(|e| eprintln!("студия: {e}")).ok();
    let mut route = super::io::load_route();
    let mut setup = super::io::load_setup();
    let mut failed_load = false;
    let xruns = Arc::new(AtomicU64::new(0));
    let mut pending = Vec::new();
    let mut session: Option<Engine> = None;
    loop {
        let output = match super::io::open_output(&route.output, setup.buffer) {
            Ok(output) => output,
            Err(error) => {
                if let Ok(mut slot) = STATUS.lock() {
                    let st = slot.get_or_insert_with(Default::default);
                    st.error = error;
                    st.input_ok = false;
                }
                match rx.recv_timeout(Duration::from_secs(2)) {
                    Ok(Cmd::Route(output, input)) => route = super::io::Route { output, input },
                    Ok(Cmd::Setup(s)) => setup = s,
                    Ok(other) => pending.push(other),
                    Err(RecvTimeoutError::Disconnected) => return Err("звук остановлен".into()),
                    Err(RecvTimeoutError::Timeout) => {}
                }
                continue;
            }
        };
        let sr = output.config.sample_rate;
        let chans = output.config.channels.max(1) as usize;
        let mut eng = match session.take() {
            Some(mut old) => {
                old.finish_take();
                let mut next = Engine::new(old.sf.clone(), sr);
                next.command(Cmd::Load(old.proj.clone()));
                next.tempo = old.tempo;
                next.beat = old.beat;
                next.playing = old.playing;
                next.looped = old.looped;
                next.metronome = old.metronome;
                next.armed = old.armed.filter(|i| *i < next.chans.len());
                if next.playing {
                    next.seek(next.beat);
                }
                next
            }
            None => Engine::new(sf.clone(), sr),
        };
        eng.set_threads(setup.threads);
        let input = super::io::open_input(&route.input, sr).ok();
        eng.input_ok = input.is_some();
        for cmd in pending.drain(..) {
            eng.command(cmd);
        }
        if let Ok(mut slot) = STATUS.lock() {
            let st = slot.get_or_insert_with(Default::default);
            st.ready = true;
            st.error.clear();
            st.input_ok = eng.input_ok;
            st.tempo = eng.tempo;
        }
        if !matches!(
            output.format,
            cpal::SampleFormat::F32 | cpal::SampleFormat::I16
        ) {
            if let Ok(mut slot) = STATUS.lock() {
                let st = slot.get_or_insert_with(Default::default);
                st.error = format!("формат вывода {:?} не поддержан", output.format);
            }
            session = Some(eng);
            std::thread::park_timeout(Duration::from_secs(2));
            continue;
        }
        let ring = Arc::new(super::io::Ring::new(32_768));
        let period = Arc::new(AtomicU32::new(0));
        let (ring_cb, period_cb, xruns_cb) = (ring.clone(), period.clone(), xruns.clone());
        let me = std::thread::current();
        let debug = std::env::var_os("ELY_AUDIO_DEBUG").is_some();
        let debug_cb = debug;
        let finish = move |samples: usize, got: usize| {
            let frames = samples / chans;
            period_cb.store(frames as u32, Ordering::Relaxed);
            if got < frames {
                xruns_cb.fetch_add(1, Ordering::Relaxed);
                if debug_cb {
                    eprintln!("СРЫВ: просили {frames}, было {got}");
                }
            }
            me.unpark();
        };
        let playback = match output.format {
            cpal::SampleFormat::F32 => output.device.build_output_stream::<f32, _, _>(
                output.config,
                move |buf, _| finish(buf.len(), ring_cb.pop(buf, chans)),
                report_audio,
                None,
            ),
            cpal::SampleFormat::I16 => output.device.build_output_stream::<i16, _, _>(
                output.config,
                move |buf, _| finish(buf.len(), ring_cb.pop_i16(buf, chans)),
                report_audio,
                None,
            ),
            other => unreachable!("формат {other:?} отсеян выше"),
        };
        let playback = match playback {
            Ok(stream) => stream,
            Err(error) => {
                if let Ok(mut slot) = STATUS.lock() {
                    let st = slot.get_or_insert_with(Default::default);
                    st.error = error.to_string();
                }
                session = Some(eng);
                std::thread::park_timeout(Duration::from_secs(2));
                continue;
            }
        };
        let queue = Arc::new(super::io::Queue::new(sr as usize / 4));
        let capture = input.and_then(|input| {
            let channels = input.config.channels.max(1) as usize;
            let mut follow = super::io::Follow::new(input.config.sample_rate, sr);
            let incoming = queue.clone();
            let built = match input.format {
                cpal::SampleFormat::F32 => input.device.build_input_stream::<f32, _, _>(
                    input.config,
                    move |buf, _| follow.capture(buf, channels, |s| s, &incoming),
                    report_audio,
                    None,
                ),
                cpal::SampleFormat::I16 => input.device.build_input_stream::<i16, _, _>(
                    input.config,
                    move |buf, _| {
                        follow.capture(buf, channels, |s| f32::from(s) / 32768.0, &incoming)
                    },
                    report_audio,
                    None,
                ),
                _ => return None,
            };
            built.ok()
        });
        if capture.is_none() {
            eng.input_ok = false;
            if let Ok(mut slot) = STATUS.lock()
                && let Some(st) = slot.as_mut()
            {
                st.input_ok = false;
            }
        }
        let mut bl = vec![0f32; SPAN];
        let mut br = vec![0f32; SPAN];
        let mut mic = [0.0; SPAN];
        let prefill = (setup.buffer as usize * setup.lead as usize).min(ring.capacity());
        while ring.ready() < prefill {
            let n = (prefill - ring.ready()).min(SPAN);
            queue.pop_into(&mut mic[..n]);
            eng.feed(&mic[..n]);
            eng.chunk(n, &mut bl[..n], &mut br[..n]);
            ring.push(&bl[..n], &br[..n]);
        }
        if playback.play().is_err() {
            drop(capture);
            drop(playback);
            session = Some(eng);
            std::thread::park_timeout(Duration::from_secs(2));
            continue;
        }
        if let Some(capture) = &capture {
            let _ = capture.play();
        }
        super::pool::mark_audio();
        let (mut busy, mut made, mut stamp, mut shown) =
            (Duration::ZERO, 0usize, Instant::now(), Instant::now());
        let mut load = 0.0f32;
        let mut rebuild = false;
        let mut flight = None;
        while !rebuild {
            match poll_load(&mut flight) {
                Ok(Some((p, ready))) => {
                    let t = Instant::now();
                    eng.load_with(p, ready);
                    if failed_load {
                        failed_load = false;
                        if let Ok(mut slot) = STATUS.lock() {
                            slot.get_or_insert_with(Default::default).error.clear();
                        }
                    }
                    if debug && t.elapsed() > Duration::from_millis(4) {
                        eprintln!(
                            "МЕДЛЕННО: подстановка загрузки {:.1} мс",
                            t.elapsed().as_secs_f64() * 1e3
                        );
                    }
                }
                Ok(None) => {}
                Err(error) => {
                    eng.command(Cmd::Stop);
                    failed_load = true;
                    if let Ok(mut slot) = STATUS.lock() {
                        slot.get_or_insert_with(Default::default).error = error.to_owned();
                    }
                }
            }
            for _ in 0..64 {
                if flight.is_some() || rebuild {
                    break;
                }
                match rx.try_recv() {
                    Ok(Cmd::Load(p)) => {
                        let have = eng.sigs();
                        let (tx, done) = channel();
                        let sf = eng.sf.clone();
                        let project = p.clone();
                        match std::thread::Builder::new()
                            .name("ely-daw-load".into())
                            .spawn(move || {
                                let ready = prepare(&project, &have, sf.as_ref(), sr);
                                let _ = tx.send((project, ready));
                            }) {
                            Ok(_) => flight = Some(done),
                            Err(error) => {
                                eprintln!(
                                    "студия: фоновая загрузка недоступна, собираю синхронно: {error}"
                                );
                                eng.load(p);
                                failed_load = false;
                            }
                        }
                    }
                    Ok(Cmd::Route(output, input)) => {
                        route = super::io::Route { output, input };
                        rebuild = true;
                    }
                    Ok(Cmd::Setup(s)) => {
                        if s.threads != setup.threads {
                            eng.set_threads(s.threads);
                        }
                        rebuild |= s.buffer != setup.buffer;
                        setup = s;
                    }
                    Ok(Cmd::XrunsReset) => xruns.store(0, Ordering::Relaxed),
                    Ok(_) if failed_load => continue,
                    Ok(cmd) => {
                        let t = Instant::now();
                        let name = if debug {
                            format!("{:?}", std::mem::discriminant(&cmd))
                        } else {
                            String::new()
                        };
                        eng.command(cmd);
                        if debug && t.elapsed() > Duration::from_millis(4) {
                            eprintln!(
                                "МЕДЛЕННО: команда {name} {:.1} мс",
                                t.elapsed().as_secs_f64() * 1e3
                            );
                        }
                    }
                    Err(TryRecvError::Empty) => break,
                    Err(TryRecvError::Disconnected) => return Err("звук остановлен".into()),
                }
            }
            let dev = (period.load(Ordering::Relaxed) as usize).max(setup.buffer as usize);
            let target = (dev * setup.lead as usize).clamp(SPAN, ring.capacity());
            let ready = ring.ready();
            if ready < target {
                let n = (target - ready).min(SPAN);
                let t = Instant::now();
                queue.pop_into(&mut mic[..n]);
                eng.feed(&mic[..n]);
                eng.chunk(n, &mut bl[..n], &mut br[..n]);
                busy += t.elapsed();
                if debug && t.elapsed() > Duration::from_millis(4) {
                    eprintln!(
                        "МЕДЛЕННО: кусок {n} кадров {:.1} мс (готово было {ready})",
                        t.elapsed().as_secs_f64() * 1e3
                    );
                }
                made += n;
                ring.push(&bl[..n], &br[..n]);
            } else {
                if shown.elapsed() >= Duration::from_millis(15) {
                    eng.publish(ring.ready());
                    shown = Instant::now();
                }
                let quarter =
                    Duration::from_micros((dev as u64 * 250_000 / u64::from(sr.max(1))).max(250));
                std::thread::park_timeout(quarter);
            }
            if shown.elapsed() > Duration::from_millis(30) {
                eng.publish(ring.ready());
                shown = Instant::now();
            }
            if stamp.elapsed() > Duration::from_millis(400) {
                if made > 0 {
                    let audio = made as f64 / f64::from(sr.max(1));
                    load = (busy.as_secs_f64() / audio) as f32;
                }
                busy = Duration::ZERO;
                made = 0;
                stamp = Instant::now();
                if let Ok(mut slot) = STATUS.try_lock()
                    && let Some(st) = slot.as_mut()
                {
                    st.load = load;
                    st.xruns = xruns.load(Ordering::Relaxed);
                    st.period = dev as u32;
                    st.latency_ms =
                        (dev * setup.lead as usize + dev) as f32 * 1000.0 / sr.max(1) as f32;
                    st.threads = eng.pool.threads() + 1;
                    st.rate = sr;
                }
            }
        }
        drop(capture);
        drop(playback);
        ring.clear();
        session = Some(eng);
    }
}

pub fn take_loud() -> (f32, f32) {
    let mut g = STATUS.lock().unwrap();
    let Some(s) = g.as_mut() else {
        return (-70.0, 0.0);
    };
    (s.lufs_s, std::mem::take(&mut s.true_peak))
}

pub fn program_loud() -> (f32, f32, f32) {
    STATUS
        .lock()
        .unwrap()
        .as_ref()
        .map_or((-70.0, 0.0, -120.0), |s| s.program)
}

pub fn take_ins_gr() -> Vec<f32> {
    let mut g = STATUS.lock().unwrap();
    g.as_mut()
        .map(|s| {
            let peaks = s.ins_gr.clone();
            s.ins_gr.fill(0.0);
            peaks
        })
        .unwrap_or_default()
}

pub fn take_meters() -> (Vec<f32>, Vec<f32>, (f32, f32)) {
    let mut g = STATUS.lock().unwrap();
    let Some(s) = g.as_mut() else {
        return (Vec::new(), Vec::new(), (0.0, 0.0));
    };
    let m = s.meters.clone();
    let ins = s.ins_meters.clone();
    let master = s.master;
    s.master = (0.0, 0.0);
    s.meters.fill(0.0);
    s.ins_meters.fill(0.0);
    (m, ins, master)
}

pub(super) fn audition_render(
    p: Project,
    start: f64,
    seconds: f64,
) -> Result<super::model::Sample, String> {
    const SR: u32 = 48_000;
    let active = p
        .chans
        .iter()
        .zip(&p.notes)
        .filter(|(c, n)| !c.mute && !n.is_empty());
    if active
        .clone()
        .any(|(c, _)| matches!(c.generator, Gen::Silent))
    {
        return Err(
            "В отрывке есть активный VST3 или недоступный инструмент. Сначала сведи его в аудио."
                .into(),
        );
    }
    let sf = active
        .clone()
        .any(|(c, _)| matches!(c.generator, Gen::Gm { .. }))
        .then(load_soundfont)
        .transpose()?;
    let bps = p.tempo / 60.0;
    let preroll = (start / bps).clamp(0.0, 2.0);
    let skip = (preroll * f64::from(SR)).round() as usize;
    let frames = (seconds.clamp(0.5, 12.0) * f64::from(SR)).round() as usize;
    let mut engine = Engine::offline(sf, SR);
    engine.load_offline(Arc::new(p))?;
    engine.command(Cmd::Play(start - skip as f64 / f64::from(SR) * bps));
    let (mut scratch_l, mut scratch_r) = ([0.0; BLOCK], [0.0; BLOCK]);
    let (mut l, mut r) = (Vec::with_capacity(frames), Vec::with_capacity(frames));
    let mut peak = 0.0f32;
    let mut done = 0;
    while done < skip + frames {
        let n = (skip + frames - done).min(BLOCK);
        engine.chunk(n, &mut scratch_l, &mut scratch_r);
        let begin = skip.saturating_sub(done).min(n);
        let (left, right) = (&scratch_l[begin..n], &scratch_r[begin..n]);
        for &sample in left.iter().chain(right) {
            if !sample.is_finite() {
                return Err("Движок вернул некорректный сигнал.".into());
            }
            peak = peak.max(sample.abs());
        }
        l.extend_from_slice(left);
        r.extend_from_slice(right);
        done += n;
    }
    Ok(super::model::Sample { sr: SR, l, r, peak })
}

const WAV_RATE: u32 = 48_000;

pub fn export_wav(
    p: Arc<Project>,
    path: &std::path::Path,
    progress: impl FnMut(f32),
) -> Result<(), String> {
    let end = p.length + 2.0;
    export_window(p, path, 0.0, end, progress)
}

#[cfg(test)]
fn export_span(
    p: Arc<Project>,
    path: &std::path::Path,
    span: super::timeline::Span,
) -> Result<(), String> {
    export_window(p, path, span.start, span.end, |_| {})
}

pub fn export_stems(
    p: Arc<Project>,
    jobs: &[(usize, std::path::PathBuf)],
    delivery: super::deliver::Delivery,
    start: f64,
    end: f64,
    workers: usize,
) -> Result<usize, String> {
    use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
    let next = AtomicUsize::new(0);
    let stop = AtomicBool::new(false);
    let written = AtomicUsize::new(0);
    let error: Mutex<Option<String>> = Mutex::new(None);
    let workers = workers.clamp(1, jobs.len().max(1));
    let pool = (workers > 1).then_some(0);
    std::thread::scope(|sc| {
        for _ in 0..workers {
            sc.spawn(|| {
                while !stop.load(Ordering::Relaxed) {
                    let Some((index, path)) = jobs.get(next.fetch_add(1, Ordering::Relaxed)) else {
                        break;
                    };
                    match export_stem_in(p.clone(), *index, path, delivery, start, end, pool) {
                        Ok(true) => {
                            written.fetch_add(1, Ordering::Relaxed);
                        }
                        Ok(false) => {}
                        Err(e) => {
                            stop.store(true, Ordering::Relaxed);
                            error
                                .lock()
                                .unwrap_or_else(|e| e.into_inner())
                                .get_or_insert(e);
                        }
                    }
                }
            });
        }
    });
    match error.into_inner().unwrap_or_else(|e| e.into_inner()) {
        Some(e) => Err(e),
        None => Ok(written.into_inner()),
    }
}

pub fn stem_workers() -> usize {
    (std::thread::available_parallelism()
        .map(|n| n.get())
        .unwrap_or(2)
        / 2)
    .clamp(1, 4)
}

pub fn export_delivery(
    p: Arc<Project>,
    path: &std::path::Path,
    delivery: super::deliver::Delivery,
    start: f64,
    end: f64,
) -> Result<(), String> {
    let frames = render_range(p, delivery.rate, start, end)?;
    super::deliver::write_mix(path, &frames, delivery)
}

fn export_stem_in(
    p: Arc<Project>,
    index: usize,
    path: &std::path::Path,
    delivery: super::deliver::Delivery,
    start: f64,
    end: f64,
    pool: Option<usize>,
) -> Result<bool, String> {
    let project = stem_solo(&p, index);
    let (project, skip) = stem_cut(project, index);
    let frames = render_range_skip(Arc::new(project), delivery.rate, start, end, skip, pool)?;
    let peak = frames.iter().fold(0.0f32, |m, x| m.max(x.abs()));
    if index > 0 && peak < 1.0e-4 {
        return Ok(false);
    }
    super::deliver::write_mix(path, &frames, delivery)?;
    Ok(true)
}

fn stem_cut(mut project: Project, index: usize) -> (Project, Vec<bool>) {
    let n = project.inserts.len();
    if index == 0 || index >= n {
        return (project, Vec::new());
    }
    let mut need = vec![false; n];
    need[0] = true;
    need[index] = true;
    loop {
        let mut grew = false;
        for (m, ins) in project.inserts.iter().enumerate() {
            if need[m] {
                continue;
            }
            let feeds = ins
                .sends
                .iter()
                .map(|(t, _)| *t)
                .chain(ins.pre.iter().copied())
                .any(|t| need.get(t).copied().unwrap_or(false));
            if feeds {
                need[m] = true;
                grew = true;
            }
        }
        if !grew {
            break;
        }
    }
    let to = |insert: usize| if insert < n { insert } else { 0 };
    for (c, notes) in project.chans.iter().zip(project.notes.iter_mut()) {
        if !need[to(c.insert)] {
            notes.clear();
        }
    }
    project.audio.retain(|a| need[to(a.insert)]);
    (project, need.iter().map(|x| !x).collect())
}

fn stem_solo(p: &Project, index: usize) -> Project {
    let mut project = p.clone();
    if index > 0 {
        for (n, insert) in project.inserts.iter_mut().enumerate() {
            if n == 0 {
                insert.fx.clear();
                insert.mute = false;
                insert.solo = false;
            } else {
                insert.solo = n == index;
                insert.to_master = n == index;
            }
        }
        if let Some(insert) = project.inserts.get_mut(index) {
            insert.to_master = true;
            insert.mute = false;
        }
    }
    project
}

pub fn export_midi(p: &Project, path: &std::path::Path, names: &[String]) -> Result<(), String> {
    use super::deliver::MidiPart;
    let parts: Vec<MidiPart> = p
        .chans
        .iter()
        .zip(&p.notes)
        .enumerate()
        .filter(|(_, (c, n))| !c.mute && !n.is_empty())
        .map(|(i, (c, n))| {
            let (program, drums) = match &c.generator {
                Gen::Gm { program, drums } => (Some((*program).clamp(0, 127) as u8), *drums),
                Gen::Faust(id, _) => (None, id == "udar"),
                _ => (None, false),
            };
            MidiPart {
                name: names.get(i).cloned().unwrap_or_default(),
                program,
                drums,
                notes: n.clone(),
            }
        })
        .collect();
    super::deliver::write_song_midi(path, p, &parts)
}

pub(super) fn render_span(
    p: Arc<Project>,
    start_beat: f64,
    end_beat: f64,
) -> Result<super::model::Sample, String> {
    let frames = render_range(p, 48_000, start_beat, end_beat)?;
    let (mut l, mut r) = (
        Vec::with_capacity(frames.len() / 2),
        Vec::with_capacity(frames.len() / 2),
    );
    for c in frames.as_chunks::<2>().0 {
        l.push(c[0]);
        r.push(c[1]);
    }
    let peak = l.iter().chain(&r).fold(0.0f32, |m, x| m.max(x.abs()));
    Ok(super::model::Sample {
        sr: 48_000,
        l,
        r,
        peak,
    })
}

pub(super) fn render_mono(p: Arc<Project>, max_secs: f64) -> Result<Vec<f32>, String> {
    let end = p.length.min(max_secs * p.tempo / 60.0).max(1.0);
    let frames = render_range(p, 48_000, 0.0, end)?;
    Ok(frames
        .as_chunks::<2>()
        .0
        .iter()
        .map(|c| (c[0] + c[1]) * 0.5)
        .collect())
}

pub(super) fn render_raw(p: Arc<Project>, end_beat: f64) -> Result<super::model::Sample, String> {
    const SR: u32 = 48_000;
    let end = (p.seconds_at(end_beat) * f64::from(SR)).round();
    if !end.is_finite() || end <= 0.0 || end > 30.0 * 60.0 * f64::from(SR) {
        return Err("Канал пустой или длиннее 30 минут.".into());
    }
    let end = end as usize;
    let needs_bank = p
        .chans
        .iter()
        .zip(&p.notes)
        .any(|(c, n)| !c.mute && !n.is_empty() && matches!(c.generator, Gen::Gm { .. }));
    let sf = if needs_bank {
        Some(load_soundfont()?)
    } else {
        None
    };
    let mut engine = Engine::offline(sf, SR);
    engine.raw = true;
    engine.load_offline(p)?;
    engine.command(Cmd::Play(0.0));
    let (mut l, mut r) = (Vec::with_capacity(end), Vec::with_capacity(end));
    let (mut bl, mut br) = ([0.0; BLOCK], [0.0; BLOCK]);
    let mut done = 0;
    while done < end {
        let n = (end - done).min(BLOCK);
        engine.chunk(n, &mut bl, &mut br);
        if bl[..n].iter().chain(&br[..n]).any(|x| !x.is_finite()) {
            return Err("Движок вернул некорректный сигнал.".into());
        }
        l.extend_from_slice(&bl[..n]);
        r.extend_from_slice(&br[..n]);
        done += n;
    }
    let peak = l.iter().chain(&r).fold(0.0f32, |m, x| m.max(x.abs()));
    Ok(super::model::Sample { sr: SR, l, r, peak })
}

fn render_range(
    p: Arc<Project>,
    rate: u32,
    start_beat: f64,
    end_beat: f64,
) -> Result<Vec<f32>, String> {
    render_range_skip(p, rate, start_beat, end_beat, Vec::new(), None)
}

fn render_range_skip(
    p: Arc<Project>,
    rate: u32,
    start_beat: f64,
    end_beat: f64,
    skip_ins: Vec<bool>,
    pool: Option<usize>,
) -> Result<Vec<f32>, String> {
    let rate = if rate == 44_100 { 44_100 } else { 48_000 };
    let start = (p.seconds_at(start_beat) * f64::from(rate)).round();
    let end = (p.seconds_at(end_beat) * f64::from(rate)).round();
    if !start.is_finite()
        || !end.is_finite()
        || start < 0.0
        || end <= start
        || end > 30.0 * 60.0 * f64::from(rate)
    {
        return Err("Неверные границы или конец позже 30 минут.".into());
    }
    let (start, end) = (start as usize, end as usize);
    let needs_bank = p
        .chans
        .iter()
        .zip(&p.notes)
        .any(|(c, n)| !c.mute && !n.is_empty() && matches!(c.generator, Gen::Gm { .. }));
    let sf = if needs_bank {
        Some(load_soundfont()?)
    } else {
        None
    };
    let mut engine = Engine::offline(sf, rate);
    engine.skip_ins = skip_ins;
    if let Some(extra) = pool {
        engine.pool = super::pool::Pool::offline(extra);
    }
    engine.load_offline(p)?;
    engine.command(Cmd::Play(0.0));
    let mut out = Vec::with_capacity((end - start) * 2);
    let (mut l, mut r) = ([0.0; BLOCK], [0.0; BLOCK]);
    let mut done = 0;
    while done < end {
        let n = (end - done).min(BLOCK);
        engine.chunk(n, &mut l, &mut r);
        for k in start.saturating_sub(done).min(n)..n {
            if !l[k].is_finite() || !r[k].is_finite() {
                return Err("Движок вернул некорректный сигнал.".into());
            }
            out.push(l[k]);
            out.push(r[k]);
        }
        done += n;
    }
    Ok(out)
}

fn export_window(
    p: Arc<Project>,
    path: &std::path::Path,
    start: f64,
    end: f64,
    mut progress: impl FnMut(f32),
) -> Result<(), String> {
    use std::io::BufWriter;
    use std::sync::atomic::{AtomicU64, Ordering};

    let start = (p.seconds_at(start) * f64::from(WAV_RATE)).round();
    let end = (p.seconds_at(end) * f64::from(WAV_RATE)).round();
    if !start.is_finite()
        || !end.is_finite()
        || start < 0.0
        || end <= start
        || end > 30.0 * 60.0 * f64::from(WAV_RATE)
    {
        return Err("Неверные границы WAV или конец диапазона позже 30 минут.".into());
    }
    let (start, end) = (start as usize, end as usize);
    let active = p
        .chans
        .iter()
        .zip(&p.notes)
        .filter(|(c, n)| !c.mute && !n.is_empty());
    let needs_bank = active
        .clone()
        .any(|(c, _)| matches!(c.generator, Gen::Gm { .. }));
    let sf = if needs_bank {
        Some(load_soundfont()?)
    } else {
        None
    };
    let mut engine = Engine::offline(sf, WAV_RATE);
    engine.load_offline(p)?;
    engine.command(Cmd::Play(0.0));
    let spec = hound::WavSpec {
        channels: 2,
        sample_rate: WAV_RATE,
        bits_per_sample: 16,
        sample_format: hound::SampleFormat::Int,
    };

    static NEXT: AtomicU64 = AtomicU64::new(0);
    let id = NEXT.fetch_add(1, Ordering::Relaxed);
    let temp = path.with_file_name(format!(".ely-wav-{}-{id}.tmp", std::process::id()));
    let file = std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&temp)
        .map_err(|e| e.to_string())?;
    let write = || -> Result<(), String> {
        let mut writer =
            hound::WavWriter::new(BufWriter::new(file), spec).map_err(|e| e.to_string())?;
        let (mut l, mut r) = ([0.0; BLOCK], [0.0; BLOCK]);
        let mut done = 0;
        while done < end {
            let n = (end - done).min(BLOCK);
            engine.chunk(n, &mut l, &mut r);
            for k in start.saturating_sub(done).min(n)..n {
                for v in [l[k], r[k]] {
                    writer
                        .write_sample((v.clamp(-1.0, 1.0) * 32767.0) as i16)
                        .map_err(|e| e.to_string())?;
                }
            }
            done += n;
            if done >= start && done % (WAV_RATE as usize) < BLOCK {
                progress((done - start) as f32 / (end - start) as f32);
            }
        }
        writer.finalize().map_err(|e| e.to_string())?;
        std::fs::rename(&temp, path).map_err(|e| e.to_string())?;
        progress(1.0);
        Ok(())
    };
    let result = write();
    if result.is_err() {
        let _ = std::fs::remove_file(&temp);
    }
    result
}

pub fn program(instrument: &str) -> (i32, bool) {
    let p = match instrument {
        "рояль" => 0,
        "челеста" => 8,
        "орган" => 19,
        "гитара" => 24,
        "бас" => 33,
        "струнные" => 48,
        "скрипка" => 40,
        "виолончель" => 42,
        "хор" => 52,
        "труба" => 56,
        "валторна" => 60,
        "флейта" => 73,
        "кларнет" => 71,
        "гобой" => 68,
        "арфа" => 46,
        "пэд" => 89,
        "щипок" => 45,
        "синт" => 81,
        "элизиум" => 81,
        "ударные" => return (0, true),
        _ => 0,
    };
    (p, false)
}

#[cfg(test)]
#[path = "engine_bench.rs"]
mod bench;

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn meters_wait_for_first_audio_block() {
        let initial = Status::default();
        assert_eq!(initial.lufs_s, -70.0);
        assert_eq!(initial.lufs_m, -70.0);
        assert_eq!(initial.program, (-70.0, 0.0, -120.0));
        assert_eq!(initial.preview_at, -1.0);
        assert_eq!(initial.true_peak, 0.0);
    }

    use crate::daw::model::{Mode, build};
    use serde_json::json;

    #[test]
    #[ignore = "Requires an installed copy of Surge XT Effects"]
    fn studio_vst_ready_before_first_frame() {
        let song = json!({"tempo":120, "meter":[4,4],
            "mixer":{"inserts":[{"fx":[{"type":"vst3","plugin":"Surge XT Effects"}]}]}});
        let mut engine = Engine::offline(None, 48_000);
        engine
            .load_offline(Arc::new(build(&song, &Mode::Song, &[], &[])))
            .unwrap();
        let FxSt::Vst(cell, ..) = &engine.ins[1].fx[0].st else {
            panic!("нет слота")
        };
        assert!(cell.lock().unwrap().is_some());
    }

    #[test]
    fn sampler_without_audio_never_substitutes_a_piano() {
        let mut song = json!({
            "tempo":120, "meter":[4,4],
            "tracks":[{"instrument":"сэмплер","sample":"missing-kick-9b01.wav"}],
            "patterns":[{"id":1,"beats":4,"notes":[{"track":0,"pitch":60,"start":0,"dur":1,"vel":100}]}],
            "clips":[{"pattern":1,"start":0,"lane":0}]
        });
        let p = build(&song, &Mode::Song, &[], &[]);
        assert!(matches!(GenRt::new(&p.chans[0].generator, None, 48000), GenRt::Silent));
        let err = render_span(Arc::new(p), 0.0, 0.25).err().unwrap();
        assert!(err.contains("missing-kick-9b01.wav") && err.contains('1'), "{err}");
        song["tracks"][0]["mute"] = json!(true);
        let probe = |v: &serde_json::Value| {
            render_span(Arc::new(build(v, &Mode::Song, &[], &[])), 0.0, 0.25)
        };
        assert!(probe(&song).is_ok());
        song["tracks"][0]["mute"] = json!(false);
        song["patterns"][0]["notes"] = json!([]);
        assert!(probe(&song).is_ok());
    }

    #[test]
    fn studio_missing_vst_must_not_render_dry_audio() {
        let mut song = json!({
            "tempo":120, "meter":[4,4],
            "tracks":[{"name":"Keys","instrument":"синт","insert":1}],
            "patterns":[{"id":1,"beats":4,"notes":[{"track":0,"pitch":60,"start":0,"dur":1,"vel":100}]}],
            "clips":[{"pattern":1,"start":0,"lane":0}],
            "mixer":{"inserts":[{"fx":[{"type":"vst3","plugin":"MissingStudioFX_9b01"}]}]}
        });
        let probe = |v: &serde_json::Value| {
            render_span(Arc::new(build(v, &Mode::Song, &[], &[])), 0.0, 0.25)
        };
        let err = probe(&song)
            .err()
            .expect("активный эффект потерян без предупреждения");
        assert!(
            err.contains("VST3") && err.contains("MissingStudioFX_9b01"),
            "{err}"
        );
        song["mixer"]["inserts"][0]["fx"][0]["on"] = json!(false);
        assert!(probe(&song).unwrap().peak > 0.001);
        song["tracks"][0]["instrument"] = json!("vst");
        song["tracks"][0]["vst"] = json!({"plugin":"MissingStudioKeys_9b01"});
        assert!(probe(&song).err().unwrap().contains("VST3"));
        song["tracks"][0]["mute"] = json!(true);
        assert!(probe(&song).is_ok());
    }

    #[test]
    fn soloing_a_bus_lets_its_sources_through() {
        let song = json!({
            "tempo": 120, "meter": [4, 4],
            "tracks": [{"name": "a", "instrument": "элизиум", "ely": {"id": "razlom", "params": {}}, "insert": 1, "volume": 0.5},
                       {"name": "b", "instrument": "элизиум", "ely": {"id": "razlom", "params": {}}, "insert": 3, "volume": 0.5}],
            "patterns": [{"id": 1, "beats": 4.0, "notes": [{"track": 0, "pitch": 48, "start": 0, "dur": 3, "vel": 100},
                                                          {"track": 1, "pitch": 55, "start": 0, "dur": 3, "vel": 100}]}],
            "clips": [{"lane": 0, "pattern": 1, "start": 0.0}],
            "mixer": {"inserts": [{"name": "src", "master": false, "sends": [{"to": 2, "level": 1.0}]},
                                  {"name": "bus"}, {"name": "other"}], "master": {"vol": 0.8}},
        });
        let solo = [false, false, true, false];
        let mix = render_span(Arc::new(build(&song, &Mode::Song, &[], &solo)), 0.0, 4.0).unwrap();
        assert!(mix.peak > 0.01, "соло шины — тишина (пик {})", mix.peak);
        let mut alone = song.clone();
        alone["tracks"][0]["mute"] = json!(true);
        let mix = render_span(Arc::new(build(&alone, &Mode::Song, &[], &solo)), 0.0, 4.0).unwrap();
        assert!(
            mix.peak < 1e-4,
            "чужая вставка звучит при соло шины (пик {})",
            mix.peak
        );
    }

    #[test]
    fn note_properties_travel_from_the_project_to_the_voice() {
        let song = |pan: f64| {
            json!({
                "tempo": 120, "meter": [4, 4],
                "tracks": [{"name": "a", "instrument": "элизиум", "ely": {"id": "razlom", "params": {}}, "volume": 0.5}],
                "patterns": [{"id": 1, "beats": 4.0, "notes": [
                    {"track": 0, "pitch": 48, "start": 2, "dur": 1.5, "vel": 100, "pan": pan},
                    {"track": 0, "pitch": 50, "start": 0, "dur": 0.5, "vel": 1}]}],
                "clips": [{"lane": 0, "pattern": 1, "start": 0.0}],
                "mixer": {"inserts": [], "master": {"vol": 0.8}},
            })
        };
        let p = build(&song(-1.0), &Mode::Song, &[], &[]);
        assert_eq!(
            (p.note_x(0, 0).pan, p.note_x(0, 1).pan),
            (0.0, -1.0),
            "свойства — за своими нотами"
        );
        let ratio = |pan: f64| {
            let mix =
                render_span(Arc::new(build(&song(pan), &Mode::Song, &[], &[])), 0.0, 4.0).unwrap();
            let e = |v: &[f32]| v[50_400..78_000].iter().map(|x| x * x).sum::<f32>();
            e(&mix.l) / e(&mix.r).max(1e-12)
        };
        let (mid, left) = (ratio(0.0), ratio(-1.0));
        assert!(
            (mid - 1.0).abs() < 0.2 && left > mid * 2.0,
            "середина {mid:.2}, панорама −1 {left:.1}"
        );
    }

    #[test]
    fn a_cut_stem_sounds_exactly_like_the_full_solo() {
        let raw = json!({
            "tempo": 120, "meter": [4, 4],
            "tracks": [{"name": "a", "instrument": "элизиум", "ely": {"id": "pixel", "params": {}}, "insert": 1, "volume": 0.4},
                       {"name": "b", "instrument": "элизиум", "ely": {"id": "razlom", "params": {}}, "insert": 2, "volume": 0.4},
                       {"name": "c", "instrument": "элизиум", "ely": {"id": "pixel", "params": {}}, "insert": 0, "volume": 0.2},
                       {"name": "d", "instrument": "элизиум", "ely": {"id": "pixel", "params": {}}, "insert": 4, "volume": 0.4}],
            "patterns": [{"id": 1, "beats": 4.0, "notes": [{"track": 0, "pitch": 72, "start": 0, "dur": 1, "vel": 90},
                                                          {"track": 1, "pitch": 36, "start": 1, "dur": 2, "vel": 100},
                                                          {"track": 2, "pitch": 79, "start": 0.5, "dur": 0.5, "vel": 80},
                                                          {"track": 3, "pitch": 60, "start": 2, "dur": 1, "vel": 100}]}],
            "clips": [{"lane": 0, "pattern": 1, "start": 0.0}],
            "mixer": {"inserts": [
                {"fx": [], "sends": [{"to": 3, "level": 0.5}, {"to": 2, "level": 0.0}]},
                {"fx": [{"type": "comp", "on": true, "mix": 1.0, "p": {"ratio": 6, "sidechain": 1}}]},
                {"fx": [{"type": "reverb", "on": true, "mix": 1.0, "p": {}}]},
                {"fx": [{"type": "limiter", "on": true, "mix": 1.0, "p": {"ceiling": -3.0, "lookahead": 5.0}}]}],
                "master": {"vol": 0.8}},
        });
        let p = build(&raw, &Mode::Song, &[], &[]);
        assert!(p.inserts.len() >= 5, "вставок {}", p.inserts.len());
        for index in 1..p.inserts.len() {
            let solo = stem_solo(&p, index);
            let full = render_range(Arc::new(solo.clone()), 48_000, 0.0, 6.0).unwrap();
            let (cut, skip) = stem_cut(solo, index);
            let fast =
                render_range_skip(Arc::new(cut), 48_000, 0.0, 6.0, skip.clone(), Some(0)).unwrap();
            assert!(
                full == fast,
                "стем {index}: звук разошёлся (пропущены {skip:?})"
            );
        }
        let (_, skip) = stem_cut(stem_solo(&p, 3), 3);
        assert!(!skip[1] && skip[2] && skip[4], "{skip:?}");
        let (_, skip) = stem_cut(stem_solo(&p, 2), 2);
        assert!(!skip[1] && skip[3] && skip[4], "{skip:?}");
    }

    #[test]
    fn stems_rendered_in_parallel_match_one_by_one() {
        let raw = json!({
            "tempo": 120, "meter": [4, 4],
            "tracks": [{"name": "a", "instrument": "элизиум", "ely": {"id": "pixel", "params": {}}, "insert": 1, "volume": 0.4},
                       {"name": "b", "instrument": "элизиум", "ely": {"id": "razlom", "params": {}}, "insert": 2, "volume": 0.4}],
            "patterns": [{"id": 1, "beats": 4.0, "notes": [{"track": 0, "pitch": 72, "start": 0, "dur": 1, "vel": 90},
                                                          {"track": 1, "pitch": 36, "start": 1, "dur": 2, "vel": 100}]}],
            "clips": [{"lane": 0, "pattern": 1, "start": 0.0}],
            "mixer": {"inserts": [{"fx": []}, {"fx": []}, {"fx": []}], "master": {"vol": 0.8}},
        });
        let p = Arc::new(build(&raw, &Mode::Song, &[], &[]));
        let dir = std::env::temp_dir().join(format!("ely-stems-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let d = super::super::deliver::MIXES[2].1;
        let jobs: Vec<(usize, std::path::PathBuf)> = (0..4)
            .map(|i| (i, dir.join(format!("par{i}.wav"))))
            .collect();
        let n = export_stems(p.clone(), &jobs, d, 0.0, 6.0, 3).unwrap();
        let mut seq = 0;
        for (i, path) in &jobs {
            let one = dir.join(format!("seq{i}.wav"));
            if export_stem_in(p.clone(), *i, &one, d, 0.0, 6.0, None).unwrap() {
                seq += 1;
                assert_eq!(
                    std::fs::read(&one).unwrap(),
                    std::fs::read(path).unwrap(),
                    "стем {i}"
                );
            } else {
                assert!(!path.exists(), "тихий стем {i} записан");
            }
        }
        assert_eq!(
            (n, seq),
            (3, 3),
            "мастер и два канала; третья вставка пустая"
        );
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn peak_effects_respect_ceiling_and_stereo_link() {
        let make = |key| {
            FxRt::new(
                FxDef::from_json(&json!({"type": key,
            "p":{"ceiling": -3.0, "drive": 6.0, "input": 6.0}}))
                .unwrap(),
                48_000,
            )
        };
        let (mut l, mut r) = ([2.0, 0.4, -3.0, 0.5], [1.0, 0.2, -1.5, 0.25]);
        make("limiter").process(&mut l, &mut r, 48_000.0, 120.0, None);
        assert!(l.iter().chain(&r).all(|v| v.abs() <= db(-3.0) + 1e-6));
        assert!(l.iter().zip(r).all(|(a, b)| (a - b * 2.0).abs() < 1e-6));
        let (mut l, mut r) = ([2.0f32; 256], [0.05f32; 256]);
        make("clipper").process(&mut l, &mut r, 48_000.0, 120.0, None);
        assert!(l.iter().all(|v| v.abs() <= db(-3.0) + 1e-6), "потолок");
        assert!((l[200] - db(-3.0)).abs() < 1e-3, "{}", l[200]);
        assert!(r[200] > 0.05, "вход +6 дБ: {}", r[200]);
        let mut mono = FxRt::new(
            FxDef::from_json(&json!({"type":"stereo","p":{"width":0.0}})).unwrap(),
            48_000,
        );
        let (mut l, mut r) = ([0.9, 0.0], [-0.3, 0.7]);
        mono.process(&mut l, &mut r, 48_000.0, 120.0, None);
        assert_eq!(l, r);
    }

    #[test]
    fn every_mixer_effect_is_bounded_and_forge_blocks_do_something() {
        let sig: Vec<f32> = (0..48_000)
            .map(|i| (i as f32 * 0.031).sin() * 0.4 + (i as f32 * 0.37).sin() * 0.1)
            .collect();
        for (kind, key, name) in super::super::model::FX {
            let mut fx = FxRt::new(
                FxDef::from_json(&json!({"type": key, "p": {"eq_lg": 9.0, "ut_hp": 400.0}}))
                    .unwrap(),
                48_000,
            );
            let (mut l, mut r) = (sig.clone(), sig.clone());
            for (a, b) in l.chunks_mut(256).zip(r.chunks_mut(256)) {
                fx.process(a, b, 48_000.0, 120.0, None);
            }
            assert!(
                l.iter().chain(&r).all(|v| v.is_finite() && v.abs() < 8.0),
                "{name}: выход за пределы"
            );
            if matches!(kind, FxKind::Forge(_)) {
                assert!(
                    !super::super::model::fx_params(kind).is_empty(),
                    "{name}: без ручек"
                );
                let diff = l
                    .iter()
                    .zip(&sig)
                    .map(|(a, b)| (a - b).abs())
                    .fold(0.0f32, f32::max);
                assert!(diff > 1e-3, "{name}: ничего не делает");
            }
        }
    }

    #[test]
    #[ignore = "Live Surge XT Effects VST3"]
    fn vst3_effect_slot() {
        let def = FxDef::from_json(&json!({"type": "vst3", "plugin": "Surge XT Effects"})).unwrap();
        assert!(def.vst.is_some(), "Surge XT Effects не найден");
        let mut fx = FxRt::new(def, 48_000);
        let sig: Vec<f32> = (0..4_800).map(|i| (i as f32 * 0.05).sin() * 0.3).collect();
        let mut changed = false;
        for _ in 0..100 {
            let (mut l, mut r) = (sig.clone(), sig.clone());
            for (a, b) in l.chunks_mut(256).zip(r.chunks_mut(256)) {
                fx.process(a, b, 48_000.0, 120.0, None);
            }
            assert!(l.iter().all(|v| v.is_finite()));
            if l.iter().zip(&sig).any(|(a, b)| (a - b).abs() > 1e-4) {
                changed = true;
                break;
            }
            std::thread::sleep(std::time::Duration::from_millis(50));
        }
        eprintln!("VST3-эффект обработал звук: {changed}");
    }

    #[test]
    fn sample_preview_plays_without_transport_or_master_processing() {
        let mut engine = Engine::new(None, 48_000);
        let source = super::super::model::Sample {
            l: vec![0.5; 4_800],
            r: vec![0.5; 4_800],
            sr: 24_000,
            peak: 0.5,
        };
        engine.command(Cmd::Preview(Some(Arc::new(source))));
        let (mut l, mut r) = ([0.0; BLOCK], [0.0; BLOCK]);
        engine.chunk(BLOCK, &mut l, &mut r);
        assert!(!engine.playing);
        assert!((l[16] - 0.16).abs() < 1e-6);
        assert_eq!(engine.master, (0.0, 0.0));
        engine.command(Cmd::Preview(None));
        engine.chunk(BLOCK, &mut l, &mut r);
        assert_eq!(l, [0.0; BLOCK]);
    }

    fn render(e: &mut Engine, secs: f32) -> f32 {
        let (mut l, mut r) = (vec![0f32; 64], vec![0f32; 64]);
        let mut energy = 0.0;
        for _ in 0..(e.sr as f32 * secs / 64.0) as usize {
            e.chunk(64, &mut l, &mut r);
            energy += l.iter().map(|x| x * x).sum::<f32>();
        }
        energy
    }

    fn piece(mute_ins: bool) -> serde_json::Value {
        json!({
            "tempo": 120, "meter": [4, 4],
            "tracks": [
                { "name": "Рояль", "instrument": "синт", "insert": 1 },
                { "name": "Синт", "instrument": "синт", "insert": 2 }
            ],
            "patterns": [{ "id": 1, "name": "А", "beats": 4, "notes": [
                { "track": 0, "pitch": 60, "start": 0, "dur": 1, "vel": 100 },
                { "track": 1, "pitch": 48, "start": 0, "dur": 1, "vel": 100 }
            ] }],
            "clips": [{ "pattern": 1, "start": 0, "lane": 0 }],
            "mixer": { "inserts": [
                { "name": "Рояль", "mute": mute_ins, "fx": [{ "type": "reverb", "mix": 0.5 }] },
                { "name": "Синт", "master": false, "sends": [{ "to": 1, "level": 1.0 }] }
            ] }
        })
    }

    #[test]
    fn routes_channels_through_inserts() {
        let mut e = Engine::new(None, 48_000);
        e.command(Cmd::Load(Arc::new(build(
            &piece(false),
            &Mode::Song,
            &[],
            &[],
        ))));
        e.command(Cmd::Play(0.0));
        let loud = render(&mut e, 0.5);
        assert!(loud > 1.0, "звук есть: {loud}");
        assert!(
            e.chans.iter().all(|c| c.peak > 0.0),
            "у каждого канала свой уровень"
        );
        assert!((e.beat - 1.0).abs() < 0.01, "позиция {:.3}", e.beat);
        assert_eq!(e.order, vec![2, 1]);
        e.command(Cmd::Load(Arc::new(build(
            &piece(true),
            &Mode::Song,
            &[],
            &[],
        ))));
        e.command(Cmd::Play(0.0));
        let _ = render(&mut e, 0.05);
        let silent = render(&mut e, 0.3);
        assert!(
            silent < 1e-6,
            "заглушённая вставка глушит и то, что в неё шлют: {silent}"
        );
    }

    #[test]
    fn edit_while_playing_leaves_no_hanging_notes() {
        let mut e = Engine::new(None, 48_000);
        let p = Arc::new(build(&piece(false), &Mode::Song, &[], &[]));
        e.command(Cmd::Load(p.clone()));
        e.command(Cmd::Play(0.0));
        assert!(
            render(&mut e, 0.25) > 1.0,
            "до правки играют настоящие ноты"
        );
        e.command(Cmd::Load(p));
        render(&mut e, 0.5);
        assert!(
            e.chans.iter().all(|c| c.active.is_empty()),
            "все ноты отпущены"
        );
    }

    #[test]
    fn loop_excludes_audio_starting_at_the_right_boundary() {
        use super::super::model::{AudioDef, Sample};

        let mut e = Engine::new(None, 48_000);
        let boundary = 32.0 / 24_000.0;
        let mut project = (*e.proj).clone();
        project.length = 4.0;
        project.audio.push(AudioDef {
            sample: Arc::new(Sample {
                sr: 48_000,
                l: vec![0.5; 128],
                r: vec![0.5; 128],
                peak: 0.5,
            }),
            start: boundary,
            offset: 0.0,
            len: 1.0,
            fade_in: 0.0,
            fade_out: 0.0,
            gain: 1.0,
            pan: 0.0,
            insert: 0,
            pitch: 0.0,
            speed: 1.0,
            loop_on: false,
            loop_a: 0.0,
            loop_b: 1.0,
            warps: Vec::new(),
            tonal: false,
        });
        e.command(Cmd::Load(Arc::new(project)));
        e.command(Cmd::Loop(Some((0.0, boundary))));
        e.command(Cmd::Play(0.0));
        let (mut left, mut right) = ([0.0; BLOCK], [0.0; BLOCK]);
        e.chunk(BLOCK, &mut left, &mut right);
        assert_eq!(left, [0.0; BLOCK]);
        assert_eq!(right, [0.0; BLOCK]);
    }

    fn sine_file(hz: f32, secs: f32) -> Arc<super::super::model::Sample> {
        let sr = 48_000u32;
        let n = (sr as f32 * secs) as usize;
        let wave: Vec<f32> = (0..n)
            .map(|i| (std::f32::consts::TAU * hz * i as f32 / sr as f32).sin() * 0.25)
            .collect();
        Arc::new(super::super::model::Sample {
            sr,
            l: wave.clone(),
            r: wave,
            peak: 0.25,
        })
    }

    #[test]
    fn cut_edges_get_a_splice_fade_and_the_file_start_does_not() {
        let sample = Arc::new(super::super::model::Sample {
            sr: 48_000,
            l: vec![0.5; 96_000],
            r: vec![0.5; 96_000],
            peak: 0.5,
        });
        let whole = audio_clip(sample.clone(), 2.0, 0.0, 1.0, false, 1.0);
        let (fi, fo) = super::edge_fades(&whole, 120.0);
        assert_eq!(fi, 0.0, "начало файла — атака, не трогаем");
        assert!(
            (fo - super::SPLICE_FADE * 2.0).abs() < 1e-9,
            "правый край режет файл: {fo}"
        );
        let mut tail = audio_clip(sample, 2.0, 0.0, 1.0, false, 1.0);
        tail.offset = 2.0;
        let (fi, fo) = super::edge_fades(&tail, 120.0);
        assert!(fi > 0.0, "левый край режет файл");
        assert_eq!(fo, 0.0, "конец файла — как есть");
    }

    fn audio_clip(
        sample: Arc<super::super::model::Sample>,
        len: f64,
        pitch: f32,
        speed: f32,
        loop_on: bool,
        loop_b: f32,
    ) -> super::super::model::AudioDef {
        super::super::model::AudioDef {
            sample,
            start: 0.0,
            offset: 0.0,
            len,
            fade_in: 0.0,
            fade_out: 0.0,
            gain: 1.0,
            pan: 0.0,
            insert: 0,
            pitch,
            speed,
            loop_on,
            loop_a: 0.0,
            loop_b,
            warps: Vec::new(),
            tonal: false,
        }
    }

    fn render_left(engine: &mut Engine, secs: f32) -> Vec<f32> {
        let mut heard = Vec::new();
        let (mut left, mut right) = ([0.0; BLOCK], [0.0; BLOCK]);
        let blocks = (engine.sr as f32 * secs / BLOCK as f32) as usize;
        for _ in 0..blocks {
            engine.chunk(BLOCK, &mut left, &mut right);
            heard.extend_from_slice(&left);
        }
        heard
    }

    fn band(samples: &[f32], sr: u32, hz: f32) -> f32 {
        let w = std::f32::consts::TAU * hz / sr as f32;
        let coeff = 2.0 * w.cos();
        let mut s1 = 0.0f32;
        let mut s2 = 0.0f32;
        for &v in samples {
            let s0 = v + coeff * s1 - s2;
            s2 = s1;
            s1 = s0;
        }
        s1 * s1 + s2 * s2 - coeff * s1 * s2
    }

    fn load_clip(clip: super::super::model::AudioDef) -> Engine {
        let mut engine = Engine::new(None, 48_000);
        let mut project = (*engine.proj).clone();
        project.length = 8.0;
        project.tempo = 120.0;
        project.audio.push(clip);
        engine.command(Cmd::Load(Arc::new(project)));
        engine.command(Cmd::Play(0.0));
        engine
    }

    #[test]
    fn latent_inserts_are_compensated() {
        let song = |with_limiter: bool| {
            let fx = if with_limiter {
                serde_json::json!([{"type": "limiter", "on": true, "mix": 1.0, "p": {"ceiling": 0.0, "input": 0.0, "lookahead": 5.0}}])
            } else {
                serde_json::json!([])
            };
            let p = serde_json::json!({
                "tempo": 120, "meter": [4, 4],
                "tracks": [{"name": "a", "instrument": "элизиум", "ely": {"id": "pixel", "params": {}}, "insert": 1, "volume": 0.3},
                           {"name": "b", "instrument": "элизиум", "ely": {"id": "pixel", "params": {}}, "insert": 2, "volume": 0.3}],
                "patterns": [{"id": 1, "beats": 4.0, "notes": [{"track": 0, "pitch": 72, "start": 0, "dur": 1, "vel": 90},
                                                              {"track": 1, "pitch": 72, "start": 0, "dur": 1, "vel": 90}]}],
                "clips": [{"lane": 0, "pattern": 1, "start": 0.0}],
                "mixer": {"inserts": [{"fx": fx}, {"fx": []}], "master": {"vol": 0.8}},
            });
            let pr = super::super::model::build(&p, &super::super::model::Mode::Song, &[], &[]);
            render_span(Arc::new(pr), 0.0, 2.0).unwrap()
        };
        let (a, b) = (song(true), song(false));
        let n = 48_000;
        let best = (0..600)
            .map(|lag| {
                let e: f32 = (0..n - 600).map(|k| (a.l[k + lag] - b.l[k]).powi(2)).sum();
                e
            })
            .fold(f32::MAX, f32::min);
        let energy: f32 = b.l[..n - 600].iter().map(|v| v * v).sum();
        assert!(
            best < energy * 1e-4,
            "после лучшего сдвига остаток {:.2e} от энергии",
            best / energy
        );
    }

    #[test]
    fn the_master_output_is_linear_below_the_safety_knee() {
        let mut clip = audio_clip(sine_file(1_000.0, 0.5), 0.8, 0.0, 1.0, false, 1.0);
        clip.gain = 3.0; // Master gain 0.75
        let mut engine = load_clip(clip);
        let heard = render_left(&mut engine, 0.4);
        let part = &heard[4_800..14_400];
        let peak = part.iter().fold(0.0f32, |m, v| m.max(v.abs()));
        assert!(peak > 0.3, "тон не слышен: пик {peak}");
        let h3 = band(part, 48_000, 3_000.0) / band(part, 48_000, 1_000.0).max(1e-9);
        assert!(h3 < 1e-6, "третья гармоника {:.1} дБ", 10.0 * h3.log10());
    }

    #[test]
    fn playlist_speed_keeps_pitch() {
        let mut engine = load_clip(audio_clip(sine_file(440.0, 0.4), 0.4, 0.0, 2.0, false, 1.0));
        let heard = render_left(&mut engine, 0.2);
        let at_440 = band(&heard[2_000..8_000], 48_000, 440.0);
        let at_880 = band(&heard[2_000..8_000], 48_000, 880.0);
        assert!(
            at_440 > at_880 * 3.0,
            "скорость подняла строй: 440={at_440} 880={at_880}"
        );
    }

    #[test]
    fn playlist_pitch_keeps_length() {
        let mut engine = load_clip(audio_clip(
            sine_file(440.0, 0.4),
            0.8,
            12.0,
            1.0,
            false,
            1.0,
        ));
        let heard = render_left(&mut engine, 0.4);
        let late: f32 = heard[12_000..18_000].iter().map(|x| x * x).sum();
        assert!(late > 0.5, "октава вверх оборвала клип: {late}");
        let at_880 = band(&heard[4_000..9_000], 48_000, 880.0);
        let at_440 = band(&heard[4_000..9_000], 48_000, 440.0);
        assert!(
            at_880 > at_440 * 3.0,
            "высота не сдвинулась: 880={at_880} 440={at_440}"
        );
    }

    #[test]
    fn playlist_loop_repeats() {
        let mut wave = vec![0.0f32; 24_000];
        wave[..6_000].fill(0.5);
        let sample = Arc::new(super::super::model::Sample {
            sr: 48_000,
            l: wave.clone(),
            r: wave,
            peak: 0.5,
        });
        let mut engine = load_clip(audio_clip(sample, 1.0, 0.0, 1.0, true, 0.25));
        let heard = render_left(&mut engine, 0.5);
        assert!(
            heard[19_000].abs() > 0.1,
            "луп не доиграл до конца клипа: {}",
            heard[19_000]
        );
    }

    #[test]
    fn seeking_into_a_sustained_note_keeps_it_playing() {
        let mut e = Engine::new(None, 48_000);
        e.command(Cmd::Load(Arc::new(build(
            &piece(false),
            &Mode::Song,
            &[],
            &[],
        ))));
        e.command(Cmd::Play(0.5));
        assert!(render(&mut e, 0.1) > 1.0);
        render(&mut e, 0.3);
        assert!(e.chans.iter().all(|channel| channel.active.is_empty()));
    }

    #[test]
    fn enabling_a_loop_during_playback_enters_it_from_outside() {
        let mut e = Engine::new(None, 48_000);
        e.command(Cmd::Play(1.0));
        e.command(Cmd::Loop(Some((4.0, 8.0))));
        assert_eq!(e.beat, 4.0);
        e.command(Cmd::Play(5.0));
        assert_eq!(e.beat, 5.0);
        e.command(Cmd::Loop(None));
        assert_eq!(e.beat, 5.0);
        e.command(Cmd::Loop(Some((0.0, 4.0))));
        assert_eq!(e.beat, 0.0);
    }

    #[test]
    fn the_first_block_after_wrap_keeps_the_remaining_frames() {
        let mut e = Engine::new(None, 48_000);
        let a = 2.0;
        let beat_per_frame = 120.0 / 60.0 / 48_000.0;
        let b = a + beat_per_frame * 48.0;
        e.command(Cmd::Loop(Some((a, b))));
        e.command(Cmd::Play(a));
        e.chunk(BLOCK, &mut [0.0; BLOCK], &mut [0.0; BLOCK]);
        assert!((e.beat - a - 16.0 * beat_per_frame).abs() < 1e-9);
    }

    #[test]
    fn exporting_a_range_matches_a_crop_of_the_full_mix() {
        let mut project = build(&piece(false), &Mode::Song, &[], &[]);
        project.notes[0].clear();
        let project = Arc::new(project);
        let name = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let folder = std::env::temp_dir().join(format!("ely-range-{}-{name}", std::process::id()));
        std::fs::create_dir(&folder).unwrap();
        let reference = folder.join("full.wav");
        let crop = folder.join("range.wav");
        export_wav(project.clone(), &reference, |_| {}).unwrap();
        let span = super::super::timeline::Span::between(0.8125, 1.875).unwrap();
        export_span(project.clone(), &crop, span).unwrap();
        let read = |name| {
            let mut reader = hound::WavReader::open(name).unwrap();
            assert_eq!(reader.spec().sample_rate, 48_000);
            assert_eq!(reader.spec().channels, 2);
            reader
                .samples::<i16>()
                .map(Result::unwrap)
                .collect::<Vec<_>>()
        };
        let expected = read(&reference);
        let actual = read(&crop);
        assert!(
            actual.iter().any(|&v| v != 0),
            "длинная нота и хвост эффектов слышны"
        );
        assert!(
            actual == expected[39_000..90_000],
            "WAV отличается от фрагмента полного микса"
        );
        let original = std::fs::read(&crop).unwrap();
        let invalid = super::super::timeline::Span {
            start: 1.0,
            end: 1.0,
        };
        assert!(export_span(project, &crop, invalid).is_err());
        assert_eq!(std::fs::read(&crop).unwrap(), original);
        std::fs::remove_dir_all(folder).unwrap();
    }

    #[test]
    fn pre_fader_send_feeds_the_bus_with_the_fader_down() {
        use super::super::model::{InsertDef, Project};
        let n = 48_000usize;
        let sample = Arc::new(super::super::model::Sample {
            sr: 48_000,
            l: vec![0.3; n],
            r: vec![0.3; n],
            peak: 0.3,
        });
        let run = |pre: bool| {
            let mut clip = audio_clip(sample.clone(), 2.0, 0.0, 1.0, false, 1.0);
            clip.insert = 1;
            let source = InsertDef {
                vol: 0.0,
                to_master: false,
                sends: vec![(2, 1.0)],
                pre: if pre { vec![2] } else { vec![] },
                ..InsertDef::default()
            };
            let project = Arc::new(Project {
                tempo: 120.0,
                meter: (4, 4),
                length: 2.0,
                chans: vec![],
                notes: vec![],
                props: vec![],
                inserts: vec![InsertDef::default(), source, InsertDef::default()],
                audio: vec![clip],
                autos: vec![],
                meters: vec![],
                bars: vec![],
            });
            let mut e = Engine::new(None, 48_000);
            e.load(project);
            e.command(Cmd::Play(0.0));
            render_left(&mut e, 0.3)
                .iter()
                .skip(4_000)
                .fold(0.0f32, |m, x| m.max(x.abs()))
        };
        assert!(run(true) > 0.05, "до фейдера — шина звучит");
        assert!(run(false) < 1e-4, "после фейдера — тишина");
    }

    #[test]
    fn delivery_can_be_sixteen_bit_at_44_khz() {
        use super::super::model::{InsertDef, Project};
        let project = Arc::new(Project {
            tempo: 120.0,
            meter: (4, 4),
            length: 0.2,
            chans: vec![],
            notes: vec![],
            props: vec![],
            inserts: vec![InsertDef {
                to_master: false,
                ..InsertDef::default()
            }],
            audio: vec![],
            autos: vec![],
            meters: vec![],
            bars: vec![],
        });
        let folder = std::env::temp_dir().join(format!("ely-44-{}", std::process::id()));
        std::fs::create_dir_all(&folder).unwrap();
        let path = folder.join("a.wav");
        export_delivery(project, &path, super::super::deliver::MIXES[3].1, 0.0, 0.1).unwrap();
        let reader = hound::WavReader::open(&path).unwrap();
        assert_eq!(reader.spec().sample_rate, 44_100);
        assert_eq!(reader.spec().bits_per_sample, 16);
        let _ = std::fs::remove_dir_all(folder);
    }

    #[test]
    fn tempo_clip_slows_the_transport() {
        use super::super::model::{AutoDef, InsertDef, Project, Target, tempo_norm};
        let v = tempo_norm(60.0);
        let project = Arc::new(Project {
            tempo: 120.0,
            meter: (4, 4),
            length: 16.0,
            chans: vec![],
            notes: vec![],
            props: vec![],
            inserts: vec![InsertDef {
                to_master: false,
                ..InsertDef::default()
            }],
            audio: vec![],
            autos: vec![AutoDef {
                target: Target::Tempo,
                start: 4.0,
                len: 4.0,
                offset: 0.0,
                points: vec![(0.0, v), (4.0, v)],
            }],
            meters: vec![],
            bars: vec![],
        });
        let mut e = Engine::new(None, 48_000);
        e.load(project);
        e.command(Cmd::Play(0.0));
        let (mut l, mut r) = ([0.0; BLOCK], [0.0; BLOCK]);
        for _ in 0..(3 * 48_000 / BLOCK) {
            e.chunk(BLOCK, &mut l, &mut r);
        }
        assert!((e.tempo - 60.0).abs() < 0.1, "темп {}", e.tempo);
        assert!((e.beat - 5.0).abs() < 0.05, "доля {}", e.beat);
    }

    #[test]
    fn loop_recording_cuts_a_take_per_pass() {
        use super::super::model::{InsertDef, Project};
        let project = Arc::new(Project {
            tempo: 120.0,
            meter: (4, 4),
            length: 8.0,
            chans: vec![],
            notes: vec![],
            props: vec![],
            inserts: vec![InsertDef {
                to_master: false,
                ..InsertDef::default()
            }],
            audio: vec![],
            autos: vec![],
            meters: vec![],
            bars: vec![],
        });
        let mut e = Engine::new(None, 48_000);
        e.load(project);
        e.armed = Some(0);
        e.looped = Some((0.0, 2.0)); // Two beats at 120 BPM last one second.
        e.rec_group = 7;
        e.rec = Rec::On {
            at: 0.0,
            buf: Vec::new(),
            pass: 0,
        };
        e.playing = true;
        e.feed(&vec![0.1; 48_000 * 3]);
        TAKE.lock().unwrap().clear();
        let (mut l, mut r) = ([0.0; BLOCK], [0.0; BLOCK]);
        for _ in 0..(48_000 * 5 / 2 / BLOCK) {
            e.chunk(BLOCK, &mut l, &mut r);
        }
        let takes: Vec<Take> = TAKE.lock().unwrap().drain(..).collect();
        assert_eq!(takes.len(), 2, "два полных прохода — два дубля");
        assert_eq!((takes[0].pass, takes[1].pass), (0, 1));
        assert!(takes.iter().all(|t| t.group == 7 && t.start == 0.0));
        assert!(
            takes
                .iter()
                .all(|t| (t.samples.len() as i64 - 48_000).abs() < 64),
            "{}",
            takes[0].samples.len()
        );
        assert!(
            matches!(e.rec, Rec::On { pass: 2, .. }),
            "третий проход пишется"
        );
    }

    #[test]
    fn patcher_branches_sum_and_bands_rebuild_the_source() {
        use super::super::model::FxDef;
        let run = |v: serde_json::Value, x: &[f32]| {
            let mut fx = FxRt::new(FxDef::from_json(&v).unwrap(), 48_000);
            let (mut l, mut r) = (x.to_vec(), x.to_vec());
            fx.process(&mut l, &mut r, 48_000.0, 120.0, None);
            l
        };
        let x: Vec<f32> = (0..4800)
            .map(|i| ((i as f32 * 0.013).sin() + (i as f32 * 0.41).sin()) * 0.3)
            .collect();
        let y = run(serde_json::json!({"type": "patcher"}), &x);
        assert!(x.iter().zip(&y).all(|(a, b)| (a - b).abs() < 1e-6));
        let y = run(
            serde_json::json!({"type": "patcher", "p": {"a": 0, "b": 0, "c": 0, "split": 1}}),
            &x,
        );
        assert!(
            x.iter().zip(&y).all(|(a, b)| (a - b).abs() < 1e-4),
            "делитель не теряет звук"
        );
        let y = run(
            serde_json::json!({"type": "patcher", "p": {"a": 0, "b": 0},
            "branches": [[], [{"type": "gain", "p": {"db": -6.0206}}], []]}),
            &x,
        );
        assert!(
            x.iter().zip(&y).all(|(a, b)| (a * 1.5 - b).abs() < 1e-3),
            "{} {}",
            x[100],
            y[100]
        );
    }

    #[test]
    fn loops_break_cycles() {
        let a = InsertDef {
            sends: vec![(2, 1.0)],
            ..Default::default()
        };
        let b = InsertDef {
            sends: vec![(1, 1.0)],
            ..Default::default()
        };
        let o = order(&[InsertDef::default(), a, b]);
        assert_eq!(o.len(), 2);
    }
    #[test]
    fn metronome_is_a_monitor_signal() {
        let mut e = Engine::new(None, 48_000);
        e.length = 4.0;
        let (mut l, mut r) = ([0.0; BLOCK], [0.0; BLOCK]);
        e.command(Cmd::Play(0.0));
        e.chunk(BLOCK, &mut l, &mut r);
        assert!(l.iter().all(|x| *x == 0.0));
        e.command(Cmd::Metronome(Some((1.0, 4))));
        e.command(Cmd::Play(0.0));
        e.chunk(BLOCK, &mut l, &mut r);
        assert!(l.iter().any(|x| x.abs() > 0.04));
        assert_eq!(l, r);
        e.command(Cmd::Stop);
        e.chunk(BLOCK, &mut l, &mut r);
        assert!(l.iter().all(|x| *x == 0.0));
    }

    #[test]
    #[ignore = "Live Dexed VST3 audio render"]
    fn vst3_channel_plays() {
        let p = serde_json::json!({"tempo": 120, "meter": [4, 4],
            "tracks": [{"name": "Dexed", "instrument": "vst", "vst": {"plugin": "Dexed", "params": {}}, "volume": 0.8}],
            "patterns": [{"id": 1, "notes": [{"track": 0, "pitch": 60, "start": 0, "dur": 1, "vel": 110},
                {"track": 0, "pitch": 64, "start": 1, "dur": 1, "vel": 110}]}],
            "clips": [{"pattern": 1, "start": 0, "lane": 0}]});
        let pr = Arc::new(super::super::model::build(
            &p,
            &super::super::model::Mode::Song,
            &[],
            &[],
        ));
        assert!(
            matches!(pr.chans[0].generator, Gen::Vst3(..)),
            "VST3 не найден по имени"
        );
        let out = render_range(pr, 48_000, 0.0, 2.0).unwrap();
        let rms = (out.iter().map(|x| x * x).sum::<f32>() / out.len() as f32).sqrt();
        eprintln!("rms {rms}");
        assert!(rms > 1e-3);
    }

    #[test]
    fn record_count_in_keeps_the_take_dry() {
        use super::super::model::{ChanDef, Gen, InsertDef, Project};

        let _ = super::take_ready();
        let mut engine = Engine::new(None, 48_000);
        engine.command(Cmd::Load(Arc::new(Project {
            tempo: 120.0,
            meter: (4, 4),
            length: 32.0,
            chans: vec![ChanDef {
                generator: Gen::Silent,
                vol: 1.0,
                pan: 0.0,
                mute: false,
                solo: false,
                insert: 0,
                cut: 0,
                cut_by: 0,
            }],
            notes: vec![vec![]],
            props: Vec::new(),
            inserts: vec![InsertDef {
                to_master: false,
                ..InsertDef::default()
            }],
            audio: Vec::new(),
            autos: Vec::new(),
            meters: Vec::new(),
            bars: Vec::new(),
        })));
        engine.command(Cmd::Arm(Some(0)));
        engine.command(Cmd::Record {
            at: 4.0,
            count: 1.0,
            unit: 1.0,
            per: 4,
        });
        let (mut left, mut right) = ([0.0; BLOCK], [0.0; BLOCK]);
        for _ in 0..10 {
            engine.feed(&[0.25; BLOCK]);
            engine.chunk(BLOCK, &mut left, &mut right);
        }
        assert_eq!(engine.beat, 0.0, "предсчёт ещё не двигает песню");
        assert!(
            left.iter().any(|x| x.abs() > 0.05),
            "микрофон слышен до записи"
        );
        assert!(super::take_ready().is_none());
        for _ in 0..(24_000 / BLOCK - 10) {
            engine.feed(&[0.25; BLOCK]);
            engine.chunk(BLOCK, &mut left, &mut right);
        }
        engine.feed(&[0.55; BLOCK]);
        engine.chunk(BLOCK, &mut left, &mut right);
        engine.command(Cmd::RecordStop);
        let take = super::take_ready().expect("дубль");
        assert_eq!(take.start, 4.0);
        assert_eq!(take.samples, vec![0.55; BLOCK]);
        assert!(engine.beat > 4.0);
        assert!(
            left.iter().any(|x| (x - 0.55).abs() > 0.02),
            "в колонки уходит уже прогнанный через канал сигнал"
        );
    }

    #[test]
    fn master_eq_does_not_crash_or_damage_the_mix() {
        let raw = json!({
            "tempo": 120, "meter": [4, 4],
            "tracks": [{"name": "voice", "instrument": "элизиум", "ely": {"id": "razlom", "params": {}}, "volume": 0.3}],
            "patterns": [{"id": 1, "beats": 4.0, "notes": [{"track": 0, "pitch": 60, "start": 0, "dur": 3, "vel": 90}]}],
            "clips": [{"lane": 0, "pattern": 1, "start": 0.0}],
            "mixer": {"inserts": [], "master": {"vol": 0.8, "fx": [
                {"type": "eq", "on": true, "mix": 1.0, "p": {"lo": 2.0, "mid": -1.0, "hi": 1.0}}
            ]}},
        });
        let mix = render_span(Arc::new(build(&raw, &Mode::Song, &[], &[])), 0.0, 4.0).unwrap();
        assert!(
            mix.peak.is_finite() && mix.peak > 0.01,
            "мастер EQ сломал микс: {}",
            mix.peak
        );
    }
}
