
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(usize)]
pub enum Source {
    None,
    Env2,
    Env3,
    Env4,
    AmpEnv,
    Lfo1,
    Lfo2,
    Lfo3,
    Lfo4,
    Lfo5,
    Lfo6,
    Lfo7,
    Lfo8,
    Velocity,
    Note,
    Random,
    Macro1,
    Macro2,
    Macro3,
    Macro4,
    Macro5,
    Macro6,
    Macro7,
    Macro8,
    Wheel,
}

pub const SOURCES: usize = 25;
pub const LFOS: usize = 8;
pub const MACROS: usize = 8;

impl Source {
    pub const ALL: [(Source, &'static str); SOURCES] = [
        (Source::None, "—"),
        (Source::Env2, "Env 2"),
        (Source::Env3, "Env 3"),
        (Source::Env4, "Env 4"),
        (Source::AmpEnv, "Env 1"),
        (Source::Lfo1, "LFO 1"),
        (Source::Lfo2, "LFO 2"),
        (Source::Lfo3, "LFO 3"),
        (Source::Lfo4, "LFO 4"),
        (Source::Lfo5, "LFO 5"),
        (Source::Lfo6, "LFO 6"),
        (Source::Lfo7, "LFO 7"),
        (Source::Lfo8, "LFO 8"),
        (Source::Velocity, "Velocity"),
        (Source::Note, "Note"),
        (Source::Random, "Random"),
        (Source::Macro1, "Macro 1"),
        (Source::Macro2, "Macro 2"),
        (Source::Macro3, "Macro 3"),
        (Source::Macro4, "Macro 4"),
        (Source::Macro5, "Macro 5"),
        (Source::Macro6, "Macro 6"),
        (Source::Macro7, "Macro 7"),
        (Source::Macro8, "Macro 8"),
        (Source::Wheel, "Wheel"),
    ];
    pub fn from_index(i: f32) -> Source {
        Source::ALL
            .get(i.round().max(0.0) as usize)
            .map(|(s, _)| *s)
            .unwrap_or(Source::None)
    }
    pub fn lfo(i: usize) -> Source {
        Source::ALL[Source::Lfo1 as usize + i.min(LFOS - 1)].0
    }
    pub fn macro_(i: usize) -> Source {
        Source::ALL[Source::Macro1 as usize + i.min(MACROS - 1)].0
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(usize)]
pub enum Dest {
    None,
    APos,
    APitch,
    AWarp,
    AWarp2,
    ALevel,
    APan,
    ADetune,
    ABlend,
    BPos,
    BPitch,
    BWarp,
    BWarp2,
    BLevel,
    BPan,
    BDetune,
    BBlend,
    SubLevel,
    NoiseLevel,
    F1Cut,
    F1Res,
    F1Drive,
    F1Mix,
    F2Cut,
    F2Res,
    F2Drive,
    F2Mix,
    VDrive,
    Amp,
    Pan,
    Lfo1Rate,
    Lfo2Rate,
    Lfo3Rate,
    Lfo4Rate,
    Lfo5Rate,
    Lfo6Rate,
    Lfo7Rate,
    Lfo8Rate,
    CPos,
    CDensity,
    CLen,
    CPitch,
    CLevel,
    E1Att,
    E1Dec,
    E1Sus,
    E1Rel,
    E2Att,
    E2Dec,
    Mac1,
    Mac2,
    Mac3,
    Mac4,
    Mac5,
    Mac6,
    Mac7,
    Mac8,
    FxHypMix,
    FxDistDrive,
    FxDistMix,
    FxFlMix,
    FxPhMix,
    FxChMix,
    FxDlMix,
    FxOttDepth,
    FxFltCut,
    FxFltRes,
    FxRvMix,
    FxPhFreq,
    FxEqMf,
    FxEqMg,
    FxFsShift,
    FxFsMix,
    CCross,
    CWarp,
    FilterBCut,
    FilterBRes,
    FilterBMix,
    RoomB,
    Width,
    Blur,
    Aux,
    EqLow,
    EqHigh,
    FilterMix,
    Tuning,
    CPan,
    EqLowGain,
    EqHighGain,
    DelayFeedback,
    FilterParallel,
    FilterBParallel,
    Send1From0,
    Send1From1,
    Send1From2,
    Send1From3,
    Send1From4,
    Send1From5,
    Send1From6,
    Send2From0,
    Send2From1,
    Send2From2,
    Send2From3,
    Send2From4,
    Send2From5,
    Send2From6,
    Bus1DelayFeedback,
    Bus1FxDlMix,
    Bus1FxDistDrive,
    Bus1FxDistMix,
    Bus1FxFltCut,
    Bus1FxFltRes,
    Bus1FilterMix,
    Bus1FxRvMix,
    Bus1RoomB,
    Bus1FxChMix,
    Bus1FxFlMix,
    Bus1FxHypMix,
    Bus1FxPhMix,
    Bus1EqLowGain,
    Bus1EqHighGain,
    Bus1EqLow,
    Bus1EqHigh,
    Bus1Width,
    Bus2DelayFeedback,
    Bus2FxDlMix,
    Bus2FxDistDrive,
    Bus2FxDistMix,
    Bus2FxFltCut,
    Bus2FxFltRes,
    Bus2FilterMix,
    Bus2FxRvMix,
    Bus2RoomB,
    Bus2FxChMix,
    Bus2FxFlMix,
    Bus2FxHypMix,
    Bus2FxPhMix,
    Bus2EqLowGain,
    Bus2EqHighGain,
    Bus2EqLow,
    Bus2EqHigh,
    Bus2Width,
    Point0,
    Point1,
    Point2,
    Point3,
    Point4,
    Point5,
    Point6,
    Point7,
    Point8,
    Point9,
    Point10,
    Point11,
    Point12,
    Point13,
    Point14,
    Point15,
}

pub const DESTS: usize = 158;
pub const FX_FIRST: usize = Dest::FxHypMix as usize;
pub const FX_DESTS: usize = DESTS - FX_FIRST;

impl Dest {
    pub const ALL: [(Dest, &'static str, &'static str); DESTS] = [
        (Dest::None, "—", ""),
        (Dest::APos, "A: WT Pos", "a_pos"),
        (Dest::APitch, "A: Pitch", "a_semi"),
        (Dest::AWarp, "A: Warp", "a_wamt"),
        (Dest::AWarp2, "A: Warp 2", "a_wamt2"),
        (Dest::ALevel, "A: Level", "a_level"),
        (Dest::APan, "A: Pan", "a_pan"),
        (Dest::ADetune, "A: Detune", "a_det"),
        (Dest::ABlend, "A: Blend", "a_blend"),
        (Dest::BPos, "B: WT Pos", "b_pos"),
        (Dest::BPitch, "B: Pitch", "b_semi"),
        (Dest::BWarp, "B: Warp", "b_wamt"),
        (Dest::BWarp2, "B: Warp 2", "b_wamt2"),
        (Dest::BLevel, "B: Level", "b_level"),
        (Dest::BPan, "B: Pan", "b_pan"),
        (Dest::BDetune, "B: Detune", "b_det"),
        (Dest::BBlend, "B: Blend", "b_blend"),
        (Dest::SubLevel, "Sub: Level", "sub_level"),
        (Dest::NoiseLevel, "Noise: Level", "noise_level"),
        (Dest::F1Cut, "Filter 1: Cutoff", "f1_cut"),
        (Dest::F1Res, "Filter 1: Res", "f1_res"),
        (Dest::F1Drive, "Filter 1: Drive", "f1_drive"),
        (Dest::F1Mix, "Filter 1: Mix", "f1_mix"),
        (Dest::F2Cut, "Filter 2: Cutoff", "f2_cut"),
        (Dest::F2Res, "Filter 2: Res", "f2_res"),
        (Dest::F2Drive, "Filter 2: Drive", "f2_drive"),
        (Dest::F2Mix, "Filter 2: Mix", "f2_mix"),
        (Dest::VDrive, "Voice Drive", "vd_drive"),
        (Dest::Amp, "Volume", "vol"),
        (Dest::Pan, "Voice Pan", ""),
        (Dest::Lfo1Rate, "LFO 1: Rate", "l1_rate"),
        (Dest::Lfo2Rate, "LFO 2: Rate", "l2_rate"),
        (Dest::Lfo3Rate, "LFO 3: Rate", "l3_rate"),
        (Dest::Lfo4Rate, "LFO 4: Rate", "l4_rate"),
        (Dest::Lfo5Rate, "LFO 5: Rate", "l5_rate"),
        (Dest::Lfo6Rate, "LFO 6: Rate", "l6_rate"),
        (Dest::Lfo7Rate, "LFO 7: Rate", "l7_rate"),
        (Dest::Lfo8Rate, "LFO 8: Rate", "l8_rate"),
        (Dest::CPos, "C: Position", "c_pos"),
        (Dest::CDensity, "C: Density", "c_density"),
        (Dest::CLen, "C: Grain Len", "c_len"),
        (Dest::CPitch, "C: Pitch", "c_semi"),
        (Dest::CLevel, "C: Level", "c_level"),
        (Dest::E1Att, "Env 1: Attack", "e1_a"),
        (Dest::E1Dec, "Env 1: Decay", "e1_d"),
        (Dest::E1Sus, "Env 1: Sustain", "e1_s"),
        (Dest::E1Rel, "Env 1: Release", "e1_r"),
        (Dest::E2Att, "Env 2: Attack", "e2_a"),
        (Dest::E2Dec, "Env 2: Decay", "e2_d"),
        (Dest::Mac1, "Macro 1", "mc1"),
        (Dest::Mac2, "Macro 2", "mc2"),
        (Dest::Mac3, "Macro 3", "mc3"),
        (Dest::Mac4, "Macro 4", "mc4"),
        (Dest::Mac5, "Macro 5", "mc5"),
        (Dest::Mac6, "Macro 6", "mc6"),
        (Dest::Mac7, "Macro 7", "mc7"),
        (Dest::Mac8, "Macro 8", "mc8"),
        (Dest::FxHypMix, "FX Hyper: Mix", "fx_hyp_mix"),
        (Dest::FxDistDrive, "FX Dist: Drive", "fx_dist_drive"),
        (Dest::FxDistMix, "FX Dist: Mix", "fx_dist_mix"),
        (Dest::FxFlMix, "FX Flanger: Mix", "fx_fl_mix"),
        (Dest::FxPhMix, "FX Phaser: Mix", "fx_ph_mix"),
        (Dest::FxChMix, "FX Chorus: Mix", "fx_ch_mix"),
        (Dest::FxDlMix, "FX Delay: Mix", "fx_dl_mix"),
        (Dest::FxOttDepth, "FX OTT: Depth", "fx_ott_depth"),
        (Dest::FxFltCut, "FX Filter: Cutoff", "fx_flt_cut"),
        (Dest::FxFltRes, "FX Filter: Res", "fx_flt_res"),
        (Dest::FxRvMix, "FX Reverb: Mix", "fx_rv_mix"),
        (Dest::FxPhFreq, "FX Phaser: Freq", "fx_ph_freq"),
        (Dest::FxEqMf, "FX EQ: Mid Freq", "fx_eq_mf"),
        (Dest::FxEqMg, "FX EQ: Mid Gain", "fx_eq_mg"),
        (Dest::FxFsShift, "FX Shift: Freq", "fx_fs_shift"),
        (Dest::FxFsMix, "FX Shift: Mix", "fx_fs_mix"),
        (Dest::CCross, "C: A × C", "c_cross"),
        (Dest::CWarp, "C: Warp", "c_wamt"),
        (Dest::FilterBCut, "Filter B: Cutoff", "fx_flt2_cut"),
        (Dest::FilterBRes, "Filter B: Res", "fx_flt2_res"),
        (Dest::FilterBMix, "Filter B: Mix", "fx_flt2_mix"),
        (Dest::RoomB, "Reverb B: Wet", "fx_rv2_mix"),
        (Dest::Width, "Utility: Width", "fx_ut_width"),
        (Dest::Blur, "Bode: Blur", "fx_fs_blur"),
        (Dest::Aux, "Send: Chorus", "fx_aux_send"),
        (Dest::EqLow, "EQ: Low Hz", "fx_eq_lf"),
        (Dest::EqHigh, "EQ: High Hz", "fx_eq_hf"),
        (Dest::FilterMix, "Filter: Mix", "fx_flt_mix"),
        (Dest::Tuning, "Master Tune", "master_tune"),
        (Dest::CPan, "C: Pan", "c_pan"),
        (Dest::EqLowGain, "EQ: Low Gain", "fx_eq_lg"),
        (Dest::EqHighGain, "EQ: High Gain", "fx_eq_hg"),
        (Dest::DelayFeedback, "Delay: Feedback", "fx_dl_fb"),
        (Dest::FilterParallel, "Filter: Freq 2", "fx_flt_freq2"),
        (Dest::FilterBParallel, "Filter B: Freq 2", "fx_flt2_freq2"),
        (Dest::Send1From0, "Send 1: A", "send1_0"),
        (Dest::Send1From1, "Send 1: B", "send1_1"),
        (Dest::Send1From2, "Send 1: C", "send1_2"),
        (Dest::Send1From3, "Send 1: Noise", "send1_3"),
        (Dest::Send1From4, "Send 1: Sub", "send1_4"),
        (Dest::Send1From5, "Send 1: Filter 1", "send1_5"),
        (Dest::Send1From6, "Send 1: Filter 2", "send1_6"),
        (Dest::Send2From0, "Send 2: A", "send2_0"),
        (Dest::Send2From1, "Send 2: B", "send2_1"),
        (Dest::Send2From2, "Send 2: C", "send2_2"),
        (Dest::Send2From3, "Send 2: Noise", "send2_3"),
        (Dest::Send2From4, "Send 2: Sub", "send2_4"),
        (Dest::Send2From5, "Send 2: Filter 1", "send2_5"),
        (Dest::Send2From6, "Send 2: Filter 2", "send2_6"),
        (
            Dest::Bus1DelayFeedback,
            "Bus 1: Delay: Feedback",
            "fx2_dl_fb",
        ),
        (Dest::Bus1FxDlMix, "Bus 1: FX Delay: Mix", "fx2_dl_mix"),
        (
            Dest::Bus1FxDistDrive,
            "Bus 1: FX Dist: Drive",
            "fx2_dist_drive",
        ),
        (Dest::Bus1FxDistMix, "Bus 1: FX Dist: Mix", "fx2_dist_mix"),
        (
            Dest::Bus1FxFltCut,
            "Bus 1: FX Filter: Cutoff",
            "fx2_flt_cut",
        ),
        (Dest::Bus1FxFltRes, "Bus 1: FX Filter: Res", "fx2_flt_res"),
        (Dest::Bus1FilterMix, "Bus 1: Filter: Mix", "fx2_flt_mix"),
        (Dest::Bus1FxRvMix, "Bus 1: FX Reverb: Mix", "fx2_rv_mix"),
        (Dest::Bus1RoomB, "Bus 1: Reverb B: Wet", "fx2_rv2_mix"),
        (Dest::Bus1FxChMix, "Bus 1: FX Chorus: Mix", "fx2_ch_mix"),
        (Dest::Bus1FxFlMix, "Bus 1: FX Flanger: Mix", "fx2_fl_mix"),
        (Dest::Bus1FxHypMix, "Bus 1: FX Hyper: Mix", "fx2_hyp_mix"),
        (Dest::Bus1FxPhMix, "Bus 1: FX Phaser: Mix", "fx2_ph_mix"),
        (Dest::Bus1EqLowGain, "Bus 1: EQ: Low Gain", "fx2_eq_lg"),
        (Dest::Bus1EqHighGain, "Bus 1: EQ: High Gain", "fx2_eq_hg"),
        (Dest::Bus1EqLow, "Bus 1: EQ: Low Hz", "fx2_eq_lf"),
        (Dest::Bus1EqHigh, "Bus 1: EQ: High Hz", "fx2_eq_hf"),
        (Dest::Bus1Width, "Bus 1: Utility: Width", "fx2_ut_width"),
        (
            Dest::Bus2DelayFeedback,
            "Bus 2: Delay: Feedback",
            "fx3_dl_fb",
        ),
        (Dest::Bus2FxDlMix, "Bus 2: FX Delay: Mix", "fx3_dl_mix"),
        (
            Dest::Bus2FxDistDrive,
            "Bus 2: FX Dist: Drive",
            "fx3_dist_drive",
        ),
        (Dest::Bus2FxDistMix, "Bus 2: FX Dist: Mix", "fx3_dist_mix"),
        (
            Dest::Bus2FxFltCut,
            "Bus 2: FX Filter: Cutoff",
            "fx3_flt_cut",
        ),
        (Dest::Bus2FxFltRes, "Bus 2: FX Filter: Res", "fx3_flt_res"),
        (Dest::Bus2FilterMix, "Bus 2: Filter: Mix", "fx3_flt_mix"),
        (Dest::Bus2FxRvMix, "Bus 2: FX Reverb: Mix", "fx3_rv_mix"),
        (Dest::Bus2RoomB, "Bus 2: Reverb B: Wet", "fx3_rv2_mix"),
        (Dest::Bus2FxChMix, "Bus 2: FX Chorus: Mix", "fx3_ch_mix"),
        (Dest::Bus2FxFlMix, "Bus 2: FX Flanger: Mix", "fx3_fl_mix"),
        (Dest::Bus2FxHypMix, "Bus 2: FX Hyper: Mix", "fx3_hyp_mix"),
        (Dest::Bus2FxPhMix, "Bus 2: FX Phaser: Mix", "fx3_ph_mix"),
        (Dest::Bus2EqLowGain, "Bus 2: EQ: Low Gain", "fx3_eq_lg"),
        (Dest::Bus2EqHighGain, "Bus 2: EQ: High Gain", "fx3_eq_hg"),
        (Dest::Bus2EqLow, "Bus 2: EQ: Low Hz", "fx3_eq_lf"),
        (Dest::Bus2EqHigh, "Bus 2: EQ: High Hz", "fx3_eq_hf"),
        (Dest::Bus2Width, "Bus 2: Utility: Width", "fx3_ut_width"),
        (Dest::Point0, "LFO Point 1", ""),
        (Dest::Point1, "LFO Point 2", ""),
        (Dest::Point2, "LFO Point 3", ""),
        (Dest::Point3, "LFO Point 4", ""),
        (Dest::Point4, "LFO Point 5", ""),
        (Dest::Point5, "LFO Point 6", ""),
        (Dest::Point6, "LFO Point 7", ""),
        (Dest::Point7, "LFO Point 8", ""),
        (Dest::Point8, "LFO Point 9", ""),
        (Dest::Point9, "LFO Point 10", ""),
        (Dest::Point10, "LFO Point 11", ""),
        (Dest::Point11, "LFO Point 12", ""),
        (Dest::Point12, "LFO Point 13", ""),
        (Dest::Point13, "LFO Point 14", ""),
        (Dest::Point14, "LFO Point 15", ""),
        (Dest::Point15, "LFO Point 16", ""),
    ];
    pub fn from_index(i: f32) -> Dest {
        Dest::ALL
            .get(i.round().max(0.0) as usize)
            .map(|(d, _, _)| *d)
            .unwrap_or(Dest::None)
    }
    pub fn key(self) -> &'static str {
        Dest::ALL[self as usize].2
    }
    pub fn of_key(key: &str) -> Option<Dest> {
        (!key.is_empty())
            .then(|| {
                Dest::ALL
                    .iter()
                    .find(|(_, _, k)| *k == key)
                    .map(|(d, _, _)| *d)
            })
            .flatten()
    }
}

#[derive(Clone, Copy, Debug)]
pub struct EnvParams {
    pub attack: f32,
    pub hold: f32,
    pub decay: f32,
    pub sustain: f32,
    pub release: f32,
    pub curve: f32,
}

impl Default for EnvParams {
    fn default() -> Self {
        Self {
            attack: 0.002,
            hold: 0.0,
            decay: 0.3,
            sustain: 0.8,
            release: 0.2,
            curve: 0.6,
        }
    }
}

#[derive(Clone, Copy)]
pub struct Env {
    stage: u8, // 0 attack, 1 hold, 2 decay, 3 sustain, 4 release, 5 silence
    t: f32,
    v: f32,
    from: f32,
}

impl Default for Env {
    fn default() -> Self {
        Self {
            stage: 5,
            t: 0.0,
            v: 0.0,
            from: 0.0,
        }
    }
}

impl Env {
    pub fn gate(&mut self) {
        self.stage = 0;
        self.t = 0.0;
        self.from = self.v;
    }
    pub fn release(&mut self) {
        if self.stage < 4 {
            self.stage = 4;
            self.t = 0.0;
            self.from = self.v;
        }
    }
    pub fn done(&self) -> bool {
        self.stage == 5
    }
    pub fn value(&self) -> f32 {
        self.v
    }

    #[inline]
    pub fn tick(&mut self, p: &EnvParams, dt: f32) -> f32 {
        let bend = |x: f32, c: f32| -> f32 {
            if c.abs() < 1e-3 {
                x
            } else {
                (1.0 - (-c * 4.0 * x).exp()) / (1.0 - (-c * 4.0).exp())
            }
        };
        match self.stage {
            0 => {
                self.t += dt / p.attack.max(0.0005);
                if self.t >= 1.0 {
                    self.v = 1.0;
                    self.stage = if p.hold > 0.0 { 1 } else { 2 };
                    self.t = 0.0;
                } else {
                    self.v = self.from + (1.0 - self.from) * bend(self.t, p.curve);
                }
            }
            1 => {
                self.t += dt / p.hold.max(0.0005);
                self.v = 1.0;
                if self.t >= 1.0 {
                    self.stage = 2;
                    self.t = 0.0;
                }
            }
            2 => {
                self.t += dt / p.decay.max(0.0005);
                let s = p.sustain.clamp(0.0, 1.0);
                if self.t >= 1.0 {
                    self.v = s;
                    self.stage = 3;
                } else {
                    self.v = 1.0 - (1.0 - s) * bend(self.t, p.curve);
                }
            }
            3 => self.v = p.sustain.clamp(0.0, 1.0),
            4 => {
                self.t += dt / p.release.max(0.0005);
                if self.t >= 1.0 {
                    self.v = 0.0;
                    self.stage = 5;
                } else {
                    self.v = self.from * (1.0 - bend(self.t, p.curve));
                }
            }
            _ => self.v = 0.0,
        }
        self.v
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum LfoShape {
    Sine,
    Tri,
    SawUp,
    SawDown,
    Square,
    SampleHold,
    Smooth,
    Wobble,
    Yau,
    Hit,
    Riddim,
    Steps,
    Gate16,
    Rise,
    Chop,
    ChopSwing,
    Lorenz,
    Rossler,
    Custom,
}

impl LfoShape {
    pub const ALL: [(LfoShape, &'static str); 19] = [
        (LfoShape::Sine, "Sine"),
        (LfoShape::Tri, "Triangle"),
        (LfoShape::SawUp, "Saw Up"),
        (LfoShape::SawDown, "Saw Down"),
        (LfoShape::Square, "Square"),
        (LfoShape::SampleHold, "S&H"),
        (LfoShape::Smooth, "Smooth Random"),
        (LfoShape::Wobble, "Wobble"),
        (LfoShape::Yau, "Yau"),
        (LfoShape::Hit, "Hit"),
        (LfoShape::Riddim, "Riddim"),
        (LfoShape::Steps, "Steps"),
        (LfoShape::Gate16, "Gate 1/16"),
        (LfoShape::Rise, "Rise"),
        (LfoShape::Chop, "Chop 8"),
        (LfoShape::ChopSwing, "Chop Swing"),
        (LfoShape::Lorenz, "Lorenz"),
        (LfoShape::Rossler, "Rossler"),
        (LfoShape::Custom, "Custom"),
    ];
    pub fn from_index(i: f32) -> LfoShape {
        LfoShape::ALL
            .get(i.round().max(0.0) as usize)
            .map(|(s, _)| *s)
            .unwrap_or(LfoShape::Sine)
    }
    pub fn points(self) -> &'static [(f32, f32, f32)] {
        match self {
            LfoShape::Wobble => &[(0.0, 1.0, 0.0), (1.0, 0.0, 0.75)],
            LfoShape::Yau => &[(0.0, 0.0, 0.0), (0.55, 1.0, -0.4), (1.0, 0.0, 0.5)],
            LfoShape::Hit => &[(0.0, 1.0, 0.0), (0.3, 0.0, 0.8), (1.0, 0.0, 0.0)],
            LfoShape::Riddim => &[
                (0.0, 0.0, 0.0),
                (0.04, 1.0, 0.0),
                (0.42, 0.75, 0.3),
                (0.5, 0.0, 0.6),
                (0.54, 1.0, 0.0),
                (0.92, 0.75, 0.3),
                (1.0, 0.0, 0.6),
            ],
            LfoShape::Steps => &[
                (0.0, 0.2, 0.0),
                (0.25, 0.2, 0.0),
                (0.25, 1.0, 0.0),
                (0.5, 1.0, 0.0),
                (0.5, 0.45, 0.0),
                (0.75, 0.45, 0.0),
                (0.75, 0.75, 0.0),
                (1.0, 0.75, 0.0),
            ],
            LfoShape::Gate16 => &[
                (0.0, 1.0, 0.0),
                (0.18, 1.0, 0.0),
                (0.2, 0.0, 0.0),
                (0.25, 0.0, 0.0),
                (0.25, 1.0, 0.0),
                (0.43, 1.0, 0.0),
                (0.45, 0.0, 0.0),
                (0.5, 0.0, 0.0),
                (0.5, 1.0, 0.0),
                (0.68, 1.0, 0.0),
                (0.7, 0.0, 0.0),
                (0.75, 0.0, 0.0),
                (0.75, 1.0, 0.0),
                (0.93, 1.0, 0.0),
                (0.95, 0.0, 0.0),
                (1.0, 0.0, 0.0),
            ],
            LfoShape::Rise => &[(0.0, 0.0, 0.0), (1.0, 1.0, -0.6)],
            LfoShape::Chop => &[
                (0.0, 1.0, 0.0),
                (0.09, 0.85, 0.0),
                (0.125, 0.15, 0.0),
                (0.125, 1.0, 0.0),
                (0.215, 0.85, 0.0),
                (0.25, 0.15, 0.0),
                (0.25, 1.0, 0.0),
                (0.34, 0.85, 0.0),
                (0.375, 0.15, 0.0),
                (0.375, 1.0, 0.0),
                (0.59, 0.85, 0.0),
                (0.625, 0.15, 0.0),
                (0.625, 1.0, 0.0),
                (0.84, 0.85, 0.0),
                (0.875, 0.15, 0.0),
                (1.0, 0.2, 0.0),
            ],
            LfoShape::ChopSwing => &[
                (0.0, 1.0, 0.0),
                (0.2, 0.8, 0.3),
                (0.25, 0.1, 0.0),
                (0.33, 0.95, 0.0),
                (0.45, 0.7, 0.3),
                (0.5, 0.1, 0.0),
                (0.5, 1.0, 0.0),
                (0.7, 0.8, 0.3),
                (0.75, 0.1, 0.0),
                (0.83, 0.95, 0.0),
                (0.95, 0.7, 0.3),
                (1.0, 0.1, 0.0),
            ],
            _ => &[],
        }
    }
}

#[inline]
pub fn bend(t: f32, c: f32) -> f32 {
    if c.abs() < 1e-3 {
        t
    } else {
        let k = c * 6.0;
        (1.0 - (-k * t).exp()) / (1.0 - (-k).exp())
    }
}

pub const MAX_PTS: usize = 16;

#[derive(Clone, Copy, Debug)]
pub struct Curve {
    pub pts: [(f32, f32, f32); MAX_PTS],
    pub n: usize,
}

impl Default for Curve {
    fn default() -> Self {
        let mut pts = [(0.0, 0.0, 0.0); MAX_PTS];
        pts[0] = (0.0, 0.0, 0.0);
        pts[1] = (0.5, 1.0, 0.0);
        pts[2] = (1.0, 0.0, 0.0);
        Self { pts, n: 3 }
    }
}

impl Curve {
    pub fn from_points(list: &[(f32, f32, f32)]) -> Curve {
        let mut c = Curve {
            pts: [(0.0, 0.0, 0.0); MAX_PTS],
            n: list.len().clamp(1, MAX_PTS),
        };
        for (i, p) in list.iter().take(MAX_PTS).enumerate() {
            c.pts[i] = (
                p.0.clamp(0.0, 1.0),
                p.1.clamp(0.0, 1.0),
                p.2.clamp(-1.0, 1.0),
            );
        }
        c.pts[..c.n].sort_by(|a, b| a.0.total_cmp(&b.0));
        c
    }

    #[inline]
    pub fn at(&self, x: f32) -> f32 {
        let pts = &self.pts[..self.n];
        if pts.is_empty() {
            return 0.0;
        }
        if x <= pts[0].0 {
            return pts[0].1;
        }
        for w in pts.windows(2) {
            let (a, b) = (w[0], w[1]);
            if x < b.0 {
                let span = b.0 - a.0;
                if span <= 1e-6 {
                    return b.1;
                }
                return a.1 + (b.1 - a.1) * bend((x - a.0) / span, b.2);
            }
        }
        pts[pts.len() - 1].1
    }
}

pub const SYNC_BEATS: [(f32, &str); 14] = [
    (32.0, "8 bars"),
    (16.0, "4 bars"),
    (8.0, "2 bars"),
    (4.0, "1 bar"),
    (2.0, "1/2"),
    (1.0, "1/4"),
    (0.5, "1/8"),
    (1.0 / 3.0, "1/8T"),
    (0.25, "1/16"),
    (1.0 / 6.0, "1/16T"),
    (0.125, "1/32"),
    (0.75, "1/8D"),
    (1.5, "1/4D"),
    (3.0, "1/2D"),
];

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum LfoMode {
    Free,
    Trig,
    Env,
}

impl LfoMode {
    pub const ALL: [(LfoMode, &'static str); 3] = [
        (LfoMode::Free, "Free"),
        (LfoMode::Trig, "Trig"),
        (LfoMode::Env, "Env"),
    ];
    pub fn from_index(i: f32) -> LfoMode {
        LfoMode::ALL
            .get(i.round().max(0.0) as usize)
            .map(|(m, _)| *m)
            .unwrap_or(LfoMode::Trig)
    }
}

#[derive(Clone, Copy, Debug)]
pub struct LfoParams {
    pub shape: LfoShape,
    pub rate: f32,
    pub sync: usize,
    pub mode: LfoMode,
    pub phase: f32,
    pub smooth: f32,
    pub delay: f32,
    pub rise: f32,
    pub curve: Curve,
}

impl Default for LfoParams {
    fn default() -> Self {
        Self {
            shape: LfoShape::Tri,
            rate: 2.0,
            sync: 0,
            mode: LfoMode::Trig,
            phase: 0.0,
            smooth: 0.0,
            delay: 0.0,
            rise: 0.0,
            curve: Curve::default(),
        }
    }
}

impl LfoParams {
    pub fn hz(&self, bpm: f32) -> f32 {
        if self.sync > 0 {
            let beats = SYNC_BEATS[(self.sync - 1).min(SYNC_BEATS.len() - 1)].0;
            bpm.max(20.0) / 60.0 / beats
        } else {
            self.rate
        }
    }

    pub fn shape_at(&self, x: f32) -> f32 {
        use std::f32::consts::TAU;
        match self.shape {
            LfoShape::Sine => 0.5 - 0.5 * (x * TAU).cos(),
            LfoShape::Tri => 1.0 - (2.0 * x - 1.0).abs(),
            LfoShape::SawUp => x,
            LfoShape::SawDown => 1.0 - x,
            LfoShape::Square => {
                if x < 0.5 {
                    1.0
                } else {
                    0.0
                }
            }
            LfoShape::Custom => self.curve.at(x),
            LfoShape::SampleHold | LfoShape::Smooth => 0.5,
            s => {
                let pts = s.points();
                let mut c = Curve {
                    pts: [(0.0, 0.0, 0.0); MAX_PTS],
                    n: pts.len(),
                };
                c.pts[..pts.len()].copy_from_slice(pts);
                c.at(x)
            }
        }
    }
}

#[derive(Clone, Copy, Default)]
pub struct Lfo {
    phase: f32,
    held: f32,
    next: f32,
    out: f32,
    seed: u32,
    age: f32,
    done: bool,
    curve: Option<Curve>,
    chaos: [f32; 3],
}

impl Lfo {
    pub fn phase(&self) -> f32 {
        self.phase
    }

    pub fn retrigger(&mut self, p: &LfoParams, seed: u32, clock: f64, bpm: f32) {
        self.phase = match p.mode {
            LfoMode::Free => ((clock * p.hz(bpm) as f64).fract() as f32 + p.phase).fract(),
            _ => p.phase,
        };
        self.age = 0.0;
        self.done = false;
        self.seed = seed | 1;
        self.held = 0.5 + 0.5 * self.rnd();
        self.next = 0.5 + 0.5 * self.rnd();
        if matches!(p.shape, LfoShape::Lorenz | LfoShape::Rossler) && self.chaos == [0.0; 3] {
            self.chaos = [1.0 + self.rnd(), 1.0 + self.rnd(), 20.0 + 5.0 * self.rnd()];
        }
        let pts = p.shape.points();
        self.curve = (!pts.is_empty()).then(|| {
            let mut c = Curve {
                pts: [(0.0, 0.0, 0.0); MAX_PTS],
                n: pts.len(),
            };
            c.pts[..pts.len()].copy_from_slice(pts);
            c
        });
    }
    fn rnd(&mut self) -> f32 {
        self.seed ^= self.seed << 13;
        self.seed ^= self.seed >> 17;
        self.seed ^= self.seed << 5;
        self.seed as f32 / u32::MAX as f32 * 2.0 - 1.0
    }

    #[inline]
    pub fn tick(&mut self, p: &LfoParams, dt: f32, bpm: f32, rate_mod: f32) -> f32 {
        let hz = p.hz(bpm) * rate_mod.max(0.01);
        self.age += dt;
        if self.age >= p.delay && !self.done {
            let was = self.phase;
            let next = self.phase + hz * dt;
            if next >= 1.0 && p.mode == LfoMode::Env {
                self.phase = 0.999_999;
                self.done = true;
            } else {
                self.phase = next.fract();
            }
            if self.phase < was {
                self.held = self.next;
                self.next = 0.5 + 0.5 * self.rnd();
            }
        }
        let x = self.phase;
        let raw = match p.shape {
            LfoShape::Lorenz => {
                let h = (hz * dt * 0.7).min(0.01);
                let [x, y, z] = self.chaos;
                self.chaos = [
                    x + h * 10.0 * (y - x),
                    y + h * (x * (28.0 - z) - y),
                    z + h * (x * y - 8.0 / 3.0 * z),
                ];
                ((self.chaos[0] + 20.0) / 40.0).clamp(0.0, 1.0)
            }
            LfoShape::Rossler => {
                let h = (hz * dt * 6.0).min(0.05);
                let [x, y, z] = self.chaos;
                let (x, y, z) = if z > 15.0 { (1.0, 1.0, 0.0) } else { (x, y, z) };
                self.chaos = [
                    x + h * (-y - z),
                    y + h * (x + 0.2 * y),
                    z + h * (0.2 + z * (x - 5.7)),
                ];
                ((self.chaos[0] + 11.0) / 23.0).clamp(0.0, 1.0)
            }
            LfoShape::SampleHold => self.held,
            LfoShape::Smooth => {
                let s = x * x * (3.0 - 2.0 * x);
                self.held + (self.next - self.held) * s
            }
            LfoShape::Custom => p.curve.at(x),
            _ => match &self.curve {
                Some(c) => c.at(x),
                None => p.shape_at(x),
            },
        };
        let k = if p.smooth > 0.0 {
            1.0 - (-dt / (p.smooth * 0.05)).exp()
        } else {
            1.0
        };
        self.out += (raw - self.out) * k;
        let fade = if self.age < p.delay {
            0.0
        } else if p.rise > 0.0 {
            ((self.age - p.delay) / p.rise).min(1.0)
        } else {
            1.0
        };
        self.out * fade
    }
}

#[derive(Clone, Copy, Debug)]
pub struct Slot {
    pub src: Source,
    pub via: Source,
    pub dest: Dest,
    pub amount: f32, // −1..1
    pub bipolar: bool,
}

impl Default for Slot {
    fn default() -> Self {
        Self {
            src: Source::None,
            via: Source::None,
            dest: Dest::None,
            amount: 0.0,
            bipolar: false,
        }
    }
}

pub const SLOTS: usize = 64;

#[inline]
pub fn route(slots: &[Slot], src: &[f32; SOURCES]) -> [f32; DESTS] {
    let mut out = [0.0f32; DESTS];
    for s in slots {
        let v = src[s.src as usize];
        let depth = if s.via == Source::None {
            1.0
        } else {
            src[s.via as usize]
        };
        out[s.dest as usize] += s.amount * depth * if s.bipolar { 2.0 * v - 1.0 } else { v };
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn env_reaches_sustain_and_releases() {
        let p = EnvParams {
            attack: 0.01,
            decay: 0.05,
            sustain: 0.5,
            release: 0.05,
            ..Default::default()
        };
        let mut e = Env::default();
        e.gate();
        let dt = 1.0 / 1000.0;
        for _ in 0..200 {
            e.tick(&p, dt);
        }
        assert!((e.value() - 0.5).abs() < 1e-3);
        e.release();
        for _ in 0..100 {
            e.tick(&p, dt);
        }
        assert!(e.done());
    }

    #[test]
    fn synced_lfo_follows_tempo() {
        let p = LfoParams {
            shape: LfoShape::SawUp,
            sync: 6,
            ..Default::default()
        };
        let mut l = Lfo::default();
        l.retrigger(&p, 1, 0.0, 120.0);
        let mut wraps = 0;
        let mut prev = l.tick(&p, 1.0 / 48000.0, 120.0, 1.0);
        for _ in 0..96000 - 100 {
            let v = l.tick(&p, 1.0 / 48000.0, 120.0, 1.0);
            if v < prev - 0.5 {
                wraps += 1;
            }
            prev = v;
        }
        assert!((3..=4).contains(&wraps), "{wraps}");
    }

    #[test]
    fn matrix_sums_slots() {
        let slots = [
            Slot {
                via: Source::None,
                src: Source::Lfo1,
                dest: Dest::F1Cut,
                amount: 0.5,
                bipolar: false,
            },
            Slot {
                via: Source::None,
                src: Source::Macro1,
                dest: Dest::F1Cut,
                amount: 0.25,
                bipolar: false,
            },
        ];
        let mut src = [0.0f32; SOURCES];
        src[Source::Lfo1 as usize] = 1.0;
        src[Source::Macro1 as usize] = 1.0;
        let out = route(&slots, &src);
        assert!((out[Dest::F1Cut as usize] - 0.75).abs() < 1e-6);
    }

    #[test]
    fn unipolar_by_default_bipolar_on_flag() {
        let mut src = [0.0f32; SOURCES];
        src[Source::Lfo1 as usize] = 0.0;
        let uni = [Slot {
            via: Source::None,
            src: Source::Lfo1,
            dest: Dest::F1Cut,
            amount: 0.5,
            bipolar: false,
        }];
        let bi = [Slot {
            bipolar: true,
            ..uni[0]
        }];
        assert_eq!(route(&uni, &src)[Dest::F1Cut as usize], 0.0);
        assert!((route(&bi, &src)[Dest::F1Cut as usize] + 0.5).abs() < 1e-6);
    }

    #[test]
    fn env_mode_runs_once_and_holds() {
        let p = LfoParams {
            shape: LfoShape::Wobble,
            rate: 10.0,
            mode: LfoMode::Env,
            ..Default::default()
        };
        let mut l = Lfo::default();
        l.retrigger(&p, 1, 0.0, 120.0);
        let first = l.tick(&p, 1.0 / 1000.0, 120.0, 1.0);
        assert!(first > 0.9, "{first}");
        for _ in 0..1000 {
            l.tick(&p, 1.0 / 1000.0, 120.0, 1.0);
        }
        let v = l.tick(&p, 1.0 / 1000.0, 120.0, 1.0);
        assert!(v < 0.02, "воббл «один раз» должен закрыться и стоять: {v}");
    }

    #[test]
    fn delay_and_rise_fade_lfo_in() {
        let p = LfoParams {
            shape: LfoShape::Square,
            rate: 0.1,
            delay: 0.1,
            rise: 0.1,
            ..Default::default()
        };
        let mut l = Lfo::default();
        l.retrigger(&p, 1, 0.0, 120.0);
        let at = |l: &mut Lfo, n: usize| {
            (0..n)
                .map(|_| l.tick(&p, 1.0 / 1000.0, 120.0, 1.0))
                .last()
                .unwrap()
        };
        assert_eq!(at(&mut l, 50), 0.0);
        let mid = at(&mut l, 100);
        assert!(mid > 0.3 && mid < 0.7, "{mid}");
        assert!(at(&mut l, 100) > 0.99);
    }

    #[test]
    fn curve_jumps_and_bends() {
        let c = Curve::from_points(LfoShape::Steps.points());
        assert!((c.at(0.1) - 0.2).abs() < 1e-6 && (c.at(0.3) - 1.0).abs() < 1e-6);
        let w = Curve::from_points(LfoShape::Wobble.points());
        assert!(w.at(0.5) < 0.15, "{}", w.at(0.5));
    }
}

#[test]
fn s2_via_scales_bipolar_depth() {
    let mut src = [0.0; SOURCES];
    src[Source::Macro2 as usize] = 0.25;
    let slot = Slot {
        src: Source::Lfo1,
        via: Source::Macro2,
        dest: Dest::CLevel,
        amount: 0.5,
        bipolar: true,
    };
    assert_eq!(route(&[slot], &src)[Dest::CLevel as usize], -0.125);
}
