declare name "Кротос";
declare kind "ударные";
declare description "Синтез ударных по раскладке GM: бочка, малый, клэп, хэты, томы, тарелки, ковбелл, римшот";

import("stdfaust.lib");
ely = library("ely.lib");

freq = hslider("freq[hide:1]", 440, 20, 20000, 0.01);
gain = hslider("gain[hide:1]", 0.8, 0, 1, 0.001);
gate = button("gate[hide:1]");

note = int(69 + 12 * log(freq / 440) / log(2) + 0.5);
trig = gate > gate';
dec(t) = trig : (max ~ *(exp(-1 / (max(t, 0.001) * ma.SR))));
late(ms) = trig@int(ms * ma.SR / 1000);
decAt(ms, t) = late(ms) : (max ~ *(exp(-1 / (max(t, 0.001) * ma.SR))));
is(a) = note == a;
metal(f) = sum(i, 6, os.square(f * ba.take(i + 1, (1, 1.483, 1.932, 2.546, 2.630, 3.897))));

k_tune = hslider("k_tune[n:Высота][g:Бочка][o:100][u:Гц][log]", 50, 25, 120, 0.1);
k_punch = hslider("k_punch[n:Удар (питч)][g:Бочка][o:101]", 0.6, 0, 1, 0.001);
k_pdec = hslider("k_pdec[n:Длина удара][g:Бочка][o:102][u:с][log]", 0.04, 0.005, 0.3, 0.001);
k_dec = hslider("k_dec[n:Спад][g:Бочка][o:103][u:с][log]", 0.45, 0.05, 3, 0.001);
k_click = hslider("k_click[n:Щелчок][g:Бочка][o:104]", 0.3, 0, 1, 0.001);
k_drive = hslider("k_drive[n:Перегруз][g:Бочка][o:105]", 0.2, 0, 1, 0.001);
k_lvl = hslider("k_lvl[n:Уровень][g:Бочка][o:106]", 0.9, 0, 1.5, 0.001);

s_tune = hslider("s_tune[n:Высота][g:Малый и клэп][o:200][u:Гц][log]", 190, 90, 400, 0.1);
s_tone = hslider("s_tone[n:Тон / шум][g:Малый и клэп][o:201]", 0.4, 0, 1, 0.001);
s_dec = hslider("s_dec[n:Спад тона][g:Малый и клэп][o:202][u:с][log]", 0.12, 0.02, 1, 0.001);
s_snap = hslider("s_snap[n:Хвост шума][g:Малый и клэп][o:203][u:с][log]", 0.18, 0.02, 1.5, 0.001);
c_dec = hslider("c_dec[n:Хвост клэпа][g:Малый и клэп][o:204][u:с][log]", 0.25, 0.03, 1.5, 0.001);
s_lvl = hslider("s_lvl[n:Уровень][g:Малый и клэп][o:205]", 0.8, 0, 1.5, 0.001);
c_lvl = hslider("c_lvl[n:Клэп][g:Малый и клэп][o:207]", 1, 0, 1.5, 0.001);

h_tone = hslider("h_tone[n:Окраска][g:Хэты и тарелки][o:300]", 1, 0.5, 2, 0.001);
h_cdec = hslider("h_cdec[n:Закрытый][g:Хэты и тарелки][o:301][u:с][log]", 0.05, 0.01, 0.5, 0.001);
h_odec = hslider("h_odec[n:Открытый][g:Хэты и тарелки][o:302][u:с][log]", 0.45, 0.05, 2, 0.001);
y_dec = hslider("y_dec[n:Тарелки][g:Хэты и тарелки][o:303][u:с][log]", 1.6, 0.2, 6, 0.001);
h_lvl = hslider("h_lvl[n:Уровень][g:Хэты и тарелки][o:304]", 0.6, 0, 1.5, 0.001);

t_tune = hslider("t_tune[n:Высота томов][g:Томы и перкуссия][o:400]", 1, 0.5, 2, 0.001);
t_dec = hslider("t_dec[n:Спад томов][g:Томы и перкуссия][o:401][u:с][log]", 0.4, 0.05, 2, 0.001);
p_dec = hslider("p_dec[n:Спад перкуссии][g:Томы и перкуссия][o:402][u:с][log]", 0.25, 0.02, 2, 0.001);
t_lvl = hslider("t_lvl[n:Уровень][g:Томы и перкуссия][o:403]", 0.8, 0, 1.5, 0.001);
v_vel = hslider("v_vel[n:Чувств. к силе][g:Общее][o:500]", 0.7, 0, 1, 0.001);
v_lvl = hslider("v_lvl[n:Громкость][g:Общее][o:501]", 0.8, 0, 1.5, 0.001);

k_body = hslider("k_body[n:Гармоника бочки][g:Бочка][o:107]", 0,0,1,0.001);
k_sustain = hslider("k_sustain[n:Плавность хвоста][g:Бочка][o:108]", 0,0,1,0.001);
s_wire = hslider("s_wire[n:Яркость пружин][g:Малый и клэп][o:206]", 0,0,1,0.001);
k_freq = k_tune * (1 + k_punch * 6 * dec(k_pdec));
kickEnv = dec(k_dec)*(1-k_sustain) + dec(k_dec*1.55)*k_sustain;
kick = ((os.osc(k_freq) + k_body*0.34*os.osc(k_freq*2)) * kickEnv
        + (no.noise : fi.highpass(2, 3000)) * dec(0.004) * k_click) : ely.drive(k_drive) : *(k_lvl * 1.6);
snare = ((os.osc(s_tune) * 0.6 + os.osc(s_tune * 1.62) * 0.4) * dec(s_dec) * s_tone
         + (no.noise : fi.highpass(2, 1200) : fi.lowpass(2, 9000)) * dec(s_snap) * (1 - s_tone * 0.6)) * s_lvl : fi.highshelf(2,s_wire*8,3200);
clapEnv = max(max(dec(0.008), decAt(11, 0.008)), max(decAt(22, 0.008), decAt(32, c_dec)));
clap = (no.noise : fi.bandpass(2, 900, 2400)) * clapEnv * s_lvl * c_lvl * 1.4;
hatSrc = metal(330 * h_tone) : fi.highpass(4, 7000);
hatC = hatSrc * dec(h_cdec) * h_lvl * 0.6;
hatO = hatSrc * dec(h_odec) * h_lvl * 0.6;
cym = (metal(420 * h_tone) * 0.5 + no.noise * 0.5) : fi.highpass(3, 4500) : *(dec(y_dec) * h_lvl * 0.5);
ride = (metal(510 * h_tone) : fi.bandpass(2, 3000, 9000)) * dec(y_dec * 1.4) * h_lvl * 0.35;
tomF = ba.selectn(6, max(0, min(5, int((note - 41) / 2))), 82, 98, 116, 138, 164, 196) * t_tune;
tom = os.osc(tomF * (1 + 0.6 * dec(0.03))) * dec(t_dec) * t_lvl;
bell = (os.square(587) + os.square(845)) : fi.bandpass(2, 1600, 3200) : *(dec(0.3) * t_lvl * 0.5);
rim = (os.osc(1700) * dec(0.02) + (no.noise : fi.highpass(2, 4000)) * dec(0.006)) * s_lvl;
blip = os.osc(freq) * dec(p_dec) * t_lvl;

isTom = is(41) + is(43) + is(45) + is(47) + is(48) + is(50);
known = is(35) + is(36) + is(37) + is(38) + is(39) + is(40) + is(42) + is(44) + is(46) + isTom
        + is(49) + is(57) + is(51) + is(59) + is(56);
voice = kick * (is(35) + is(36)) + snare * (is(38) + is(40)) + clap * is(39)
        + hatC * (is(42) + is(44)) + hatO * is(46) + cym * (is(49) + is(57))
        + ride * (is(51) + is(59)) + tom * isTom + bell * is(56) + rim * is(37) + blip * (known == 0);
pan = 0.25 * (is(42) + is(44) + is(46)) - 0.2 * (is(49) + is(57)) + 0.2 * (is(51) + is(59))
      + isTom * (0.4 - 0.16 * max(0, min(5, int((note - 41) / 2))));
level = (1 - v_vel * (1 - gain)) * v_lvl * 0.5;
process = voice * level <: *(sqrt((1 - pan) / 2)), *(sqrt((1 + pan) / 2));

effect = ely.fx;
