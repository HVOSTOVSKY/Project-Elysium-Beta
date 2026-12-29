declare name "Оксис";
declare kind "кислотный бас";
declare description "Пила, лестничный фильтр с акцентом и коротким спадом, саб и перегруз";

import("stdfaust.lib");
ely = library("ely.lib");

freq = hslider("freq[hide:1]", 440, 20, 20000, 0.01);
gain = hslider("gain[hide:1]", 0.8, 0, 1, 0.001);
gate = button("gate[hide:1]");

cut = hslider("cut[n:Срез][g:Фильтр][o:10][u:Гц][log]", 280, 40, 8000, 1);
res = hslider("res[n:Резонанс][g:Фильтр][o:11]", 0.72, 0, 1, 0.001);
env = hslider("env[n:Огибающая среза][g:Фильтр][o:12][u:окт]", 3.2, 0, 6, 0.01);
dec = hslider("dec[n:Спад][g:Огибающая][o:20][u:с][log]", 0.18, 0.03, 1.5, 0.001);
accent = hslider("accent[n:Акцент][g:Огибающая][o:21]", 0.7, 0, 1, 0.001);
drive = hslider("drive[n:Перегруз][g:Источник][o:30]", 0.35, 0, 1, 0.001);
sub = hslider("sub[n:Саб][g:Источник][o:31]", 0.35, 0, 1, 0.001);
square = hslider("square[n:Квадрат в пиле][g:Источник][o:32]", 0.15, 0, 1, 0.001);
glide = hslider("glide[n:Слайд][g:Огибающая][o:22][u:с]", 0, 0, 0.5, 0.001);

body = en.adsr(0.001, dec, 0.0, 0.04, gate);
hit = body * (0.35 + accent * gain);
tone = os.sawtooth(freq) * (1 - square) + os.square(freq) * square;
low = os.osc(freq * 0.5) * sub;
sig = (tone * 0.7 + low) : ely.drive(drive);
cutNow = min(8000, cut * pow(2, env * hit));
amp = body * (0.45 + 0.55 * gain) * 0.55;
process = sig, sig : ely.filter(0, cutNow, res), ely.filter(0, cutNow, res) : *(amp), *(amp);
effect = ely.fx;
