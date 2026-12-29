declare name "Сейрен";
declare kind "волновые таблицы";
declare description "Два осциллятора на волновых таблицах с морфом, унисоном, фазовым изгибом и фазовой модуляцией B → A, саб, фильтр, огибающие, LFO и эффекты";

import("stdfaust.lib");
ely = library("ely.lib");

freq = hslider("freq[hide:1]", 440, 20, 20000, 0.01);
gain = hslider("gain[hide:1]", 0.8, 0, 1, 0.001);
gate = button("gate[hide:1]");

N = 2048; F = 8; M = 8;
wt = soundfile("wt[url:{'wt'}]", 1);
rd(i) = wt(0, i) : !, !, _;
mipOf(f) = min(M - 1, max(0, int(floor(log(max(f, 1.0) / 27.5) / log(2.0)))));
tlook(b, fr, m, ph) = rd(base + i0) * (1 - u) + rd(base + i1) * u
with { base = ((b * F + fr) * M + m) * N; p = ph * N; i0 = int(p) % N; i1 = (i0 + 1) % N; u = p - floor(p); };
wtone(b, pos, f, ph) = tlook(b, f0, m, ph) * (1 - ff) + tlook(b, min(F - 1, f0 + 1), m, ph) * ff
with { fp = max(0, min(1, pos)) * (F - 1); f0 = int(fp); ff = fp - f0; m = mipOf(f); };
U = 7;
offs = (0, 1, -1, 0.5, -0.5, 0.75, -0.75);
warp(phase, amount) = phase + amount * phase * (1 - phase);
uni(b, pos, f, n, det, blend, spread, amt, pm) = par(j, U, one(j)) :> _, _
with {
  o(j) = ba.take(j + 1, offs);
  on(j) = j < n;
  w(j) = on(j) * ba.if(j == 0, 1, blend) / sqrt(1 + (n - 1) * blend * blend);
  fj(j) = f * pow(2, det * 0.6 * o(j) / 12);
  ph(j) = ma.frac(warp(ma.frac(os.lf_sawpos(fj(j)) + j * 0.31), amt) + pm);
  pan(j) = o(j) * spread * (n > 1);
  one(j) = wtone(b, pos, fj(j), ph(j)) * w(j) <: *(sqrt((1 - pan(j)) / 2)), *(sqrt((1 + pan(j)) / 2));
};
a_on = nentry("a_on[n:Вкл][g:Осц A][o:100][menu:0=выкл;1=вкл]", 1, 0, 1, 1);
a_bank = nentry("a_bank[n:Таблица][g:Осц A][o:101][menu:basic=Базовая;pwm=ШИМ;sync=Синк;fm=FM;fold=Складка;harmonic=Гармоники;formant=Форманты;metal=Металл]", 0, 0, 7, 1);
a_pos = hslider("a_pos[n:Позиция][g:Осц A][o:102]", 0.66, 0, 1, 0.001);
a_oct = nentry("a_oct[n:Октава][g:Осц A][o:103]", 0, -3, 3, 1);
a_semi = nentry("a_semi[n:Полутоны][g:Осц A][o:104]", 0, -12, 12, 1);
a_fine = hslider("a_fine[n:Тонко][g:Осц A][o:105][u:цент]", 0, -100, 100, 1);
a_uni = nentry("a_uni[n:Унисон][g:Осц A][o:106]", 1, 1, 7, 1);
a_det = hslider("a_det[n:Расстройка][g:Осц A][o:107]", 0.25, 0, 1, 0.001);
a_blend = hslider("a_blend[n:Смесь][g:Осц A][o:108]", 0.75, 0, 1, 0.001);
a_spread = hslider("a_spread[n:Ширина][g:Осц A][o:109]", 0.7, 0, 1, 0.001);
a_lvl = hslider("a_lvl[n:Уровень][g:Осц A][o:110]", 0.75, 0, 1, 0.001);
a_warp = hslider("a_warp[n:Изгиб фазы][g:Осц A][o:111][u:%]", 0, -1, 1, 0.001);
a_pm = hslider("a_pm[n:Фаза от B][g:Осц A][o:112][u:%]", 0, 0, 1, 0.001);
a_ring = hslider("a_ring[n:Кольцо от B][g:Осц A][o:113]", 0, 0, 1, 0.001);
b_on = nentry("b_on[n:Вкл][g:Осц B][o:200][menu:0=выкл;1=вкл]", 0, 0, 1, 1);
b_bank = nentry("b_bank[n:Таблица][g:Осц B][o:201][menu:basic=Базовая;pwm=ШИМ;sync=Синк;fm=FM;fold=Складка;harmonic=Гармоники;formant=Форманты;metal=Металл]", 1, 0, 7, 1);
b_pos = hslider("b_pos[n:Позиция][g:Осц B][o:202]", 0.3, 0, 1, 0.001);
b_oct = nentry("b_oct[n:Октава][g:Осц B][o:203]", 0, -3, 3, 1);
b_semi = nentry("b_semi[n:Полутоны][g:Осц B][o:204]", 0, -12, 12, 1);
b_fine = hslider("b_fine[n:Тонко][g:Осц B][o:205][u:цент]", 7, -100, 100, 1);
b_uni = nentry("b_uni[n:Унисон][g:Осц B][o:206]", 1, 1, 7, 1);
b_det = hslider("b_det[n:Расстройка][g:Осц B][o:207]", 0.25, 0, 1, 0.001);
b_blend = hslider("b_blend[n:Смесь][g:Осц B][o:208]", 0.75, 0, 1, 0.001);
b_spread = hslider("b_spread[n:Ширина][g:Осц B][o:209]", 0.7, 0, 1, 0.001);
b_lvl = hslider("b_lvl[n:Уровень][g:Осц B][o:210]", 0.6, 0, 1, 0.001);
b_warp = hslider("b_warp[n:Изгиб фазы][g:Осц B][o:211][u:%]", 0, -1, 1, 0.001);
s_lvl = hslider("s_lvl[n:Саб][g:Саб и шум][o:300]", 0, 0, 1, 0.001);
s_oct = nentry("s_oct[n:Октава саба][g:Саб и шум][o:301]", -1, -2, 0, 1);
s_shape = nentry("s_shape[n:Форма саба][g:Саб и шум][o:302][menu:0=синус;1=треугольник;2=квадрат]", 0, 0, 2, 1);
n_lvl = hslider("n_lvl[n:Шум][g:Саб и шум][o:303]", 0, 0, 1, 0.001);
n_color = hslider("n_color[n:Окраска шума][g:Саб и шум][o:304][u:Гц][log]", 9000, 200, 18000, 1);
f_type = nentry("f_type[n:Тип][g:Фильтр][o:400][menu:0=Лестничный НЧ 24;1=НЧ 12;2=ВЧ 12;3=Полоса;4=Режекция;5=выкл]", 0, 0, 5, 1);
f_cut = hslider("f_cut[n:Срез][g:Фильтр][o:401][u:Гц][log]", 6000, 20, 18000, 1);
f_res = hslider("f_res[n:Резонанс][g:Фильтр][o:402]", 0.2, 0, 1, 0.001);
f_drive = hslider("f_drive[n:Драйв][g:Фильтр][o:403]", 0, 0, 1, 0.001);
f_key = hslider("f_key[n:Слежение][g:Фильтр][o:404]", 0.3, 0, 1, 0.001);
f_env = hslider("f_env[n:Огиб. 2 → срез][g:Фильтр][o:405][u:окт]", 0, -6, 6, 0.01);
e1_a = hslider("e1_a[n:Атака][g:Огибающая 1 (громкость)][o:500][u:с][log]", 0.005, 0.001, 8, 0.001);
e1_d = hslider("e1_d[n:Спад][g:Огибающая 1 (громкость)][o:501][u:с][log]", 0.3, 0.001, 8, 0.001);
e1_s = hslider("e1_s[n:Удержание][g:Огибающая 1 (громкость)][o:502]", 0.8, 0, 1, 0.001);
e1_r = hslider("e1_r[n:Затухание][g:Огибающая 1 (громкость)][o:503][u:с][log]", 0.25, 0.001, 10, 0.001);
e2_a = hslider("e2_a[n:Атака][g:Огибающая 2 (модуляция)][o:600][u:с][log]", 0.005, 0.001, 8, 0.001);
e2_d = hslider("e2_d[n:Спад][g:Огибающая 2 (модуляция)][o:601][u:с][log]", 0.4, 0.001, 8, 0.001);
e2_s = hslider("e2_s[n:Удержание][g:Огибающая 2 (модуляция)][o:602]", 0, 0, 1, 0.001);
e2_r = hslider("e2_r[n:Затухание][g:Огибающая 2 (модуляция)][o:603][u:с][log]", 0.3, 0.001, 10, 0.001);
e2_pos = hslider("e2_pos[n:→ позиция таблиц][g:Огибающая 2 (модуляция)][o:604]", 0, -1, 1, 0.001);
e2_pitch = hslider("e2_pitch[n:→ высота][g:Огибающая 2 (модуляция)][o:605][u:полутон]", 0, -24, 24, 0.01);
l_sync = nentry("l_sync[n:Сетка][g:LFO][o:699][menu:0=Герцы;1=1/1;2=1/2;3=1/4;4=1/8;5=1/16;6=1/8T]", 0, 0, 6, 1);
l_shape = nentry("l_shape[n:Форма][g:LFO][o:700][menu:0=синус;1=треугольник;2=пила;3=квадрат;4=случайная]", 0, 0, 4, 1);
l_rate = hslider("l_rate[n:Частота][g:LFO][o:701][u:Гц][log]", 4, 0.02, 30, 0.001);
l_pitch = hslider("l_pitch[n:→ высота (вибрато)][g:LFO][o:702][u:полутон]", 0, 0, 12, 0.001);
l_cut = hslider("l_cut[n:→ срез][g:LFO][o:703][u:окт]", 0, 0, 4, 0.001);
l_pos = hslider("l_pos[n:→ позиция таблиц][g:LFO][o:704]", 0, 0, 1, 0.001);
l_amp = hslider("l_amp[n:→ громкость (тремоло)][g:LFO][o:705]", 0, 0, 1, 0.001);
l2_sync = nentry("l2_sync[n:Сетка][g:LFO 2][o:709][menu:0=Герцы;1=1/1;2=1/2;3=1/4;4=1/8;5=1/16;6=1/8T]", 0, 0, 6, 1);
l2_shape = nentry("l2_shape[n:Форма][g:LFO 2][o:710][menu:0=синус;1=треугольник;2=пила;3=квадрат;4=случайная]", 0,0,4,1);
l2_rate = hslider("l2_rate[n:Скорость][g:LFO 2][o:711][u:Гц][log]", 0.37,0.02,30,0.001);
l2_b = hslider("l2_b[n:→ позиция B][g:LFO 2][o:712]", 0,0,1,0.001);
l2_warp = hslider("l2_warp[n:→ изгиб A][g:LFO 2][o:713]", 0,0,1,0.001);
v_vel = hslider("v_vel[n:Чувств. к силе][g:Голос][o:800]", 0.6, 0, 1, 0.001);
v_lvl = hslider("v_lvl[n:Громкость][g:Голос][o:801]", 0.7, 0, 1, 0.001);
glide = hslider("glide[n:Глиссандо][g:Голос][o:802][u:с]", 0, 0, 1.5, 0.001);

env1 = en.adsr(e1_a, e1_d, e1_s, e1_r, gate);
env2 = en.adsr(e2_a, e2_d, e2_s, e2_r, gate);
ramp = os.lf_sawpos(l_rate);
lfo = ba.selectn(5, l_shape, os.osc(l_rate), os.lf_triangle(l_rate), ramp * 2 - 1,
                 os.lf_squarewave(l_rate), ba.sAndH(ramp < ramp', no.noise));

bend = env2 * e2_pitch + lfo * l_pitch;
pitchOf(oct, semi, fine) = freq * pow(2, oct + (semi + fine / 100 + bend) / 12);
posMod = env2 * e2_pos + lfo * l_pos;

lfo2 = ely.lfo(l2_shape,l2_rate);
warpA = min(1,max(-1,a_warp+lfo2*l2_warp));
bFreq = pitchOf(b_oct, b_semi, b_fine);
modB = wtone(b_bank, b_pos + posMod + lfo2*l2_b, bFreq, warp(os.lf_sawpos(bFreq), b_warp));
oscA = uni(a_bank, a_pos + posMod, pitchOf(a_oct, a_semi, a_fine), a_uni, a_det, a_blend, a_spread,
           warpA, modB * (a_pm : si.smoo) * 0.5)
       : *(a_lvl * a_on * (1 - a_ring + a_ring * modB)), *(a_lvl * a_on * (1 - a_ring + a_ring * modB));
oscB = uni(b_bank, b_pos + posMod + lfo2*l2_b, bFreq, b_uni, b_det, b_blend, b_spread, b_warp, 0)
       : *(b_lvl * b_on), *(b_lvl * b_on);
subF = freq * pow(2, s_oct + bend / 12);
sub = ba.selectn(3, s_shape, os.osc(subF), os.triangle(subF), os.square(subF)) * s_lvl <: _, _;
noise = no.noise : fi.lowpass(1, n_color) : *(n_lvl) <: _, _;

cut = max(20, min(18000, f_cut * pow(2, env2 * f_env + lfo * l_cut + f_key * log(freq / 261.63) / log(2))));
q = 0.6 + f_res * 14;
drv(x) = ma.tanh(x * (1 + f_drive * 9)) / (1 + f_drive * 2);
flt(x) = ba.selectn(6, f_type,
  ve.moog_vcf_2bn(f_res * 0.97, min(cut, ma.SR * 0.4), x) * (1 + f_res * 2.6),
  fi.svf.lp(cut, q, x), fi.svf.hp(cut, q, x), fi.svf.bp(cut, q, x), fi.svf.notch(cut, q, x), x);

amp = env1 * (1 - v_vel * (1 - gain)) * (1 - l_amp * (0.5 + 0.5 * lfo)) * v_lvl * 0.35;

process = (oscA, oscB, sub, noise) :> drv, drv : flt, flt : *(amp), *(amp);
effect = ely.fx;
