declare name "Аура";
declare kind "аналоговый";
declare description "Четыре аналоговых осциллятора с унисоном, две части со своими фильтрами, огибающие, два LFO, эффекты";

import("stdfaust.lib");
ely = library("ely.lib");

freq = hslider("freq[hide:1]", 440, 20, 20000, 0.01);
gain = hslider("gain[hide:1]", 0.8, 0, 1, 0.001);
gate = button("gate[hide:1]");

U = 6;
wave(w, f, pw) = ba.selectn(6, w, os.sawtooth(f), os.square(f), os.pulsetrain(f, pw) * 2 - 1,
                            os.triangle(f), os.osc(f), no.noise);
oscU(w, f, n, det, pw, spread, ph0) = par(j, U, one(j)) :> _, _
with {
  on(j) = j < n;
  fj(j) = f * pow(2, det * 0.8 * ely.uniOff(j) / 12);
  pan(j) = ely.uniOff(j) * spread * (n > 1);
  one(j) = wave(w, fj(j), pw) * on(j) / sqrt(n) <: *(sqrt((1 - pan(j)) / 2)), *(sqrt((1 + pan(j)) / 2));
};
o1_w = nentry("o1_w[n:Волна][g:Осц 1][o:100][menu:0=пила;1=квадрат;2=импульс;3=треугольник;4=синус;5=шум]", 0, 0, 5, 1);
o1_oct = nentry("o1_oct[n:Октава][g:Осц 1][o:101]", 0, -3, 3, 1);
o1_semi = nentry("o1_semi[n:Полутоны][g:Осц 1][o:102]", 0, -12, 12, 1);
o1_fine = hslider("o1_fine[n:Тонко][g:Осц 1][o:103][u:цент]", 0, -100, 100, 1);
o1_n = nentry("o1_n[n:Голоса][g:Осц 1][o:104]", 1, 1, 6, 1);
o1_det = hslider("o1_det[n:Расстройка][g:Осц 1][o:105]", 0.3, 0, 1, 0.001);
o1_pw = hslider("o1_pw[n:Ширина импульса][g:Осц 1][o:106]", 0.5, 0.05, 0.95, 0.001);
o1_sp = hslider("o1_sp[n:Стерео][g:Осц 1][o:107]", 0.6, 0, 1, 0.001);
o1_lvl = hslider("o1_lvl[n:Уровень][g:Осц 1][o:108]", 0.7, 0, 1, 0.001);

o2_w = nentry("o2_w[n:Волна][g:Осц 2][o:200][menu:0=пила;1=квадрат;2=импульс;3=треугольник;4=синус;5=шум]", 0, 0, 5, 1);
o2_oct = nentry("o2_oct[n:Октава][g:Осц 2][o:201]", 0, -3, 3, 1);
o2_semi = nentry("o2_semi[n:Полутоны][g:Осц 2][o:202]", 0, -12, 12, 1);
o2_fine = hslider("o2_fine[n:Тонко][g:Осц 2][o:203][u:цент]", 9, -100, 100, 1);
o2_n = nentry("o2_n[n:Голоса][g:Осц 2][o:204]", 1, 1, 6, 1);
o2_det = hslider("o2_det[n:Расстройка][g:Осц 2][o:205]", 0.3, 0, 1, 0.001);
o2_pw = hslider("o2_pw[n:Ширина импульса][g:Осц 2][o:206]", 0.5, 0.05, 0.95, 0.001);
o2_sp = hslider("o2_sp[n:Стерео][g:Осц 2][o:207]", 0.6, 0, 1, 0.001);
o2_lvl = hslider("o2_lvl[n:Уровень][g:Осц 2][o:208]", 0, 0, 1, 0.001);

o3_w = nentry("o3_w[n:Волна][g:Осц 3][o:300][menu:0=пила;1=квадрат;2=импульс;3=треугольник;4=синус;5=шум]", 1, 0, 5, 1);
o3_oct = nentry("o3_oct[n:Октава][g:Осц 3][o:301]", -1, -3, 3, 1);
o3_semi = nentry("o3_semi[n:Полутоны][g:Осц 3][o:302]", 0, -12, 12, 1);
o3_fine = hslider("o3_fine[n:Тонко][g:Осц 3][o:303][u:цент]", 0, -100, 100, 1);
o3_n = nentry("o3_n[n:Голоса][g:Осц 3][o:304]", 1, 1, 6, 1);
o3_det = hslider("o3_det[n:Расстройка][g:Осц 3][o:305]", 0.3, 0, 1, 0.001);
o3_pw = hslider("o3_pw[n:Ширина импульса][g:Осц 3][o:306]", 0.5, 0.05, 0.95, 0.001);
o3_sp = hslider("o3_sp[n:Стерео][g:Осц 3][o:307]", 0.6, 0, 1, 0.001);
o3_lvl = hslider("o3_lvl[n:Уровень][g:Осц 3][o:308]", 0, 0, 1, 0.001);

o4_w = nentry("o4_w[n:Волна][g:Осц 4][o:400][menu:0=пила;1=квадрат;2=импульс;3=треугольник;4=синус;5=шум]", 4, 0, 5, 1);
o4_oct = nentry("o4_oct[n:Октава][g:Осц 4][o:401]", -1, -3, 3, 1);
o4_semi = nentry("o4_semi[n:Полутоны][g:Осц 4][o:402]", 0, -12, 12, 1);
o4_fine = hslider("o4_fine[n:Тонко][g:Осц 4][o:403][u:цент]", 0, -100, 100, 1);
o4_n = nentry("o4_n[n:Голоса][g:Осц 4][o:404]", 1, 1, 6, 1);
o4_det = hslider("o4_det[n:Расстройка][g:Осц 4][o:405]", 0.3, 0, 1, 0.001);
o4_pw = hslider("o4_pw[n:Ширина импульса][g:Осц 4][o:406]", 0.5, 0.05, 0.95, 0.001);
o4_sp = hslider("o4_sp[n:Стерео][g:Осц 4][o:407]", 0.6, 0, 1, 0.001);
o4_lvl = hslider("o4_lvl[n:Уровень][g:Осц 4][o:408]", 0, 0, 1, 0.001);
fa_t = nentry("fa_t[n:Тип][g:Фильтр A (осц 1–2)][o:500][menu:0=Лестничный НЧ 24;1=НЧ 12;2=ВЧ 12;3=Полоса;4=Режекция;5=выкл]", 0, 0, 5, 1);
fa_c = hslider("fa_c[n:Срез][g:Фильтр A (осц 1–2)][o:501][u:Гц][log]", 5000, 20, 18000, 1);
fa_r = hslider("fa_r[n:Резонанс][g:Фильтр A (осц 1–2)][o:502]", 0.2, 0, 1, 0.001);
fa_d = hslider("fa_d[n:Драйв][g:Фильтр A (осц 1–2)][o:503]", 0, 0, 1, 0.001);
fb_t = nentry("fb_t[n:Тип][g:Фильтр B (осц 3–4)][o:600][menu:0=Лестничный НЧ 24;1=НЧ 12;2=ВЧ 12;3=Полоса;4=Режекция;5=выкл]", 1, 0, 5, 1);
fb_c = hslider("fb_c[n:Срез][g:Фильтр B (осц 3–4)][o:601][u:Гц][log]", 3000, 20, 18000, 1);
fb_r = hslider("fb_r[n:Резонанс][g:Фильтр B (осц 3–4)][o:602]", 0.2, 0, 1, 0.001);
fb_d = hslider("fb_d[n:Драйв][g:Фильтр B (осц 3–4)][o:603]", 0, 0, 1, 0.001);
f_key = hslider("f_key[n:Слежение за нотой][g:Фильтр A (осц 1–2)][o:504]", 0.3, 0, 1, 0.001);
a_a = hslider("a_a[n:Атака][g:Громкость][o:700][u:с][log]", 0.003, 0.001, 8, 0.001);
a_d = hslider("a_d[n:Спад][g:Громкость][o:701][u:с][log]", 0.3, 0.001, 8, 0.001);
a_s = hslider("a_s[n:Удержание][g:Громкость][o:702]", 0.85, 0, 1, 0.001);
a_r = hslider("a_r[n:Затухание][g:Громкость][o:703][u:с][log]", 0.2, 0.001, 10, 0.001);
a_vel = hslider("a_vel[n:Чувств. к силе][g:Громкость][o:704]", 0.5, 0, 1, 0.001);
m1_a = hslider("m1_a[n:Атака][g:Мод. огибающая 1][o:800][u:с][log]", 0.003, 0.001, 8, 0.001);
m1_d = hslider("m1_d[n:Спад][g:Мод. огибающая 1][o:801][u:с][log]", 0.35, 0.001, 8, 0.001);
m1_s = hslider("m1_s[n:Удержание][g:Мод. огибающая 1][o:802]", 0, 0, 1, 0.001);
m1_r = hslider("m1_r[n:Затухание][g:Мод. огибающая 1][o:803][u:с][log]", 0.3, 0.001, 10, 0.001);
m1_cut = hslider("m1_cut[n:→ срез A и B][g:Мод. огибающая 1][o:804][u:окт]", 0, -6, 6, 0.01);
m2_a = hslider("m2_a[n:Атака][g:Мод. огибающая 2][o:850][u:с][log]", 0.001, 0.001, 8, 0.001);
m2_d = hslider("m2_d[n:Спад][g:Мод. огибающая 2][o:851][u:с][log]", 0.08, 0.001, 8, 0.001);
m2_pitch = hslider("m2_pitch[n:→ высота][g:Мод. огибающая 2][o:852][u:полутон]", 0, -24, 24, 0.01);
l1_sync = nentry("l1_sync[n:Сетка][g:LFO 1][o:899][menu:0=Герцы;1=1/1;2=1/2;3=1/4;4=1/8;5=1/16;6=1/8T]", 0, 0, 6, 1);
l1_s = nentry("l1_s[n:Форма][g:LFO 1][o:900][menu:0=синус;1=треугольник;2=пила;3=квадрат;4=случайная]", 1, 0, 4, 1);
l1_r = hslider("l1_r[n:Частота][g:LFO 1][o:901][u:Гц][log]", 0.5, 0.02, 30, 0.001);
l1_cut = hslider("l1_cut[n:→ срез][g:LFO 1][o:902][u:окт]", 0, 0, 4, 0.001);
l1_pw = hslider("l1_pw[n:→ ширина импульса][g:LFO 1][o:903]", 0, 0, 0.45, 0.001);
l2_sync = nentry("l2_sync[n:Сетка][g:LFO 2][o:949][menu:0=Герцы;1=1/1;2=1/2;3=1/4;4=1/8;5=1/16;6=1/8T]", 0, 0, 6, 1);
l2_s = nentry("l2_s[n:Форма][g:LFO 2][o:950][menu:0=синус;1=треугольник;2=пила;3=квадрат;4=случайная]", 0, 0, 4, 1);
l2_r = hslider("l2_r[n:Частота][g:LFO 2][o:951][u:Гц][log]", 5, 0.02, 30, 0.001);
l2_pitch = hslider("l2_pitch[n:→ высота (вибрато)][g:LFO 2][o:952][u:полутон]", 0, 0, 12, 0.001);
l2_amp = hslider("l2_amp[n:→ громкость][g:LFO 2][o:953]", 0, 0, 1, 0.001);
v_lvl = hslider("v_lvl[n:Громкость][g:Громкость][o:705]", 0.7, 0, 1, 0.001);

layer = hslider("layer[n:Баланс частей A / B][g:Громкость][o:706]", 0.5,0,1,0.001);
drift = hslider("drift[n:Аналоговый дрейф][g:Громкость][o:707][u:цент]", 0,0,30,0.1);
glide = hslider("glide[n:Глиссандо][g:Громкость][o:708][u:с]", 0, 0, 1.5, 0.001);
m2_cut_b = hslider("m2_cut_b[n:→ срез B][g:Мод. огибающая 2][o:853][u:окт]", 0,-6,6,0.01);
ampEnv = en.adsr(a_a, a_d, a_s, a_r, gate);
mod1 = en.adsr(m1_a, m1_d, m1_s, m1_r, gate);
mod2 = en.adsr(m2_a, m2_d, 0, m2_d, gate);
lfo1 = ely.lfo(l1_s, l1_r);
lfo2 = ely.lfo(l2_s, l2_r);

bend = mod2 * m2_pitch + lfo2 * l2_pitch + drift/100 * (os.osc(0.27)*0.68 + os.osc(0.61)*0.32);
fOf(oct, semi, fine) = freq * pow(2, oct + (semi + fine / 100 + bend) / 12);
pwOf(pw) = max(0.05, min(0.95, pw + lfo1 * l1_pw));
osc1 = oscU(o1_w, fOf(o1_oct, o1_semi, o1_fine), o1_n, o1_det, pwOf(o1_pw), o1_sp, 0) : *(o1_lvl), *(o1_lvl);
osc2 = oscU(o2_w, fOf(o2_oct, o2_semi, o2_fine), o2_n, o2_det, pwOf(o2_pw), o2_sp, 0) : *(o2_lvl), *(o2_lvl);
osc3 = oscU(o3_w, fOf(o3_oct, o3_semi, o3_fine), o3_n, o3_det, pwOf(o3_pw), o3_sp, 0) : *(o3_lvl), *(o3_lvl);
osc4 = oscU(o4_w, fOf(o4_oct, o4_semi, o4_fine), o4_n, o4_det, pwOf(o4_pw), o4_sp, 0) : *(o4_lvl), *(o4_lvl);

modOct = mod1 * m1_cut + lfo1 * l1_cut + f_key * log(freq / 261.63) / log(2);
partA = (osc1, osc2) :> ely.drive(fa_d), ely.drive(fa_d)
        : ely.filter(fa_t, fa_c * pow(2, modOct), fa_r), ely.filter(fa_t, fa_c * pow(2, modOct), fa_r);
partB = (osc3, osc4) :> ely.drive(fb_d), ely.drive(fb_d)
        : ely.filter(fb_t, fb_c * pow(2, modOct + mod2*m2_cut_b), fb_r), ely.filter(fb_t, fb_c * pow(2, modOct + mod2*m2_cut_b), fb_r);

amp = ampEnv * (1 - a_vel * (1 - gain)) * (1 - l2_amp * (0.5 + 0.5 * lfo2)) * v_lvl * 0.35;
scale(g) = *(g), *(g);
process = ((partA : scale(min(1,2-2*layer))), (partB : scale(min(1,2*layer)))) :> *(amp), *(amp);

effect = ely.fx;
