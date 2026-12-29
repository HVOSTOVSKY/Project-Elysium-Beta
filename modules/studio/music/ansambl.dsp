declare name "Лира";
declare kind "струнный ансамбль";
declare description "Расстроенные пилы, нижняя октава, медленная атака и хор";

import("stdfaust.lib");
ely = library("ely.lib");

freq = hslider("freq[hide:1]", 440, 20, 20000, 0.01);
gain = hslider("gain[hide:1]", 0.8, 0, 1, 0.001);
gate = button("gate[hide:1]");

det = hslider("det[n:Расстройка][g:Хор][o:10][u:цент]", 14, 0, 40, 0.1);
width = hslider("width[n:Ширина][g:Хор][o:11]", 0.7, 0, 1, 0.001);
atk = hslider("atk[n:Атака][g:Огибающая][o:20][u:с][log]", 0.45, 0.02, 3, 0.001);
rel = hslider("rel[n:Затухание][g:Огибающая][o:21][u:с][log]", 0.8, 0.05, 4, 0.001);
cut = hslider("cut[n:Срез][g:Фильтр][o:30][u:Гц][log]", 2400, 200, 12000, 1);
vib = hslider("vib[n:Вибрато][g:Хор][o:12][u:цент]", 8, 0, 30, 0.1);
vib_r = hslider("vib_r[n:Скорость вибрато][g:Хор][o:13][u:Гц]", 5.2, 2, 9, 0.01);
chorus = hslider("chorus[n:Хор][g:Хор][o:14]", 0.72, 0, 1, 0.001);
low = hslider("low[n:Нижняя октава][g:Хор][o:15]", 0.28, 0, 1, 0.001);
glide = hslider("glide[n:Слайд][g:Огибающая][o:22][u:с]", 0, 0, 0.8, 0.001);

bend = 1 + os.osc(vib_r) * vib / 1200;
f(cents) = freq * bend * pow(2, cents / 1200);
saw(cents) = os.sawtooth(f(cents));
left = saw(-det) * 0.5 + saw(0) * 0.34 + saw(det * 0.5) * 0.16;
right = saw(det) * 0.5 + saw(0) * 0.34 + saw(-det * 0.5) * 0.16;
mid = (left + right) * 0.5;
side = (left - right) * 0.5 * width;
env = en.adsr(atk, 0.35, 0.82, rel, gate) * (0.55 + 0.45 * gain) * 0.42;
process = (mid + side) * env, (mid - side) * env : fi.lowpass(2, cut), fi.lowpass(2, cut);
effect = ely.fx;
