declare name "Никта";
declare kind "четырёхоператорный FM";
declare description "Четыре оператора FM, параллельная и последовательные схемы, независимые отношения частот и огибающие";

import("stdfaust.lib");
ely = library("ely.lib");

freq = hslider("freq[hide:1]", 440, 20, 20000, 0.01);
gain = hslider("gain[hide:1]", 0.8, 0, 1, 0.001);
gate = button("gate[hide:1]");

a_car = hslider("a_car[n:Несущая][g:Пара A][o:100]", 1, 0.5, 8, 0.5);
a_mod = hslider("a_mod[n:Модулятор][g:Пара A][o:101]", 2, 0.5, 12, 0.5);
a_idx = hslider("a_idx[n:Глубина][g:Пара A][o:102]", 2.4, 0, 9, 0.01);
a_dec = hslider("a_dec[n:Спад][g:Пара A][o:103][u:с][log]", 0.45, 0.02, 8, 0.001);
a_sus = hslider("a_sus[n:Удержание][g:Пара A][o:104]", 0.12, 0, 1, 0.001);
a_mix = hslider("a_mix[n:Уровень A][g:Пара A][o:105]", 1, 0, 1, 0.001);
a_atk = hslider("a_atk[n:Атака модулятора][g:Пара A][o:107][u:с][log]", 0.002, 0.001, 2, 0.001);
a_fb = hslider("a_fb[n:Обратная связь][g:Пара A][o:108]", 0, 0, 0.85, 0.001);

b_car = hslider("b_car[n:Несущая][g:Пара B][o:200]", 2, 0.5, 8, 0.5);
b_mod = hslider("b_mod[n:Модулятор][g:Пара B][o:201]", 3, 0.5, 12, 0.5);
b_idx = hslider("b_idx[n:Глубина][g:Пара B][o:202]", 1.6, 0, 9, 0.01);
b_dec = hslider("b_dec[n:Спад][g:Пара B][o:203][u:с][log]", 0.24, 0.02, 8, 0.001);
b_sus = hslider("b_sus[n:Удержание][g:Пара B][o:204]", 0, 0, 1, 0.001);
b_mix = hslider("b_mix[n:Уровень B][g:Пара B][o:205]", 0.38, 0, 1, 0.001);
b_det = hslider("b_det[n:Расстройка B][g:Пара B][o:206][u:цент]", 4, -40, 40, 0.1);

algo = nentry("algo[n:Связь пар][g:Алгоритм][o:250][menu:0=Параллельно;1=A → B;2=B → A]", 0, 0, 2, 1);
cross = hslider("cross[n:Глубина связи][g:Алгоритм][o:251]", 0, 0, 7, 0.01);

env_a = hslider("env_a[n:Атака][g:Громкость][o:300][u:с][log]", 0.008, 0.001, 4, 0.001);
env_d = hslider("env_d[n:Спад][g:Громкость][o:301][u:с][log]", 0.65, 0.01, 8, 0.001);
env_s = hslider("env_s[n:Удержание][g:Громкость][o:302]", 0.55, 0, 1, 0.001);
env_r = hslider("env_r[n:Затухание][g:Громкость][o:303][u:с][log]", 0.28, 0.01, 8, 0.001);
glide = hslider("glide[n:Глиссандо][g:Громкость][o:304][u:с]", 0, 0, 1.5, 0.001);
spread = hslider("spread[n:Ширина][g:Выход][o:400]", 0.52, 0, 1, 0.001);
cut = hslider("cut[n:Срез][g:Выход][o:401][u:Гц][log]", 9800, 50, 18000, 1);

v_fm = hslider("v_fm[n:Выражение FM от силы][g:Алгоритм][o:252]", 0,0,1,0.001);
a_harm = hslider("a_harm[n:Вторая гармоника A][g:Пара A][o:106]", 0,0,1,0.001);
b_harm = hslider("b_harm[n:Вторая гармоника B][g:Пара B][o:207]", 0,0,1,0.001);
phase(f, car, mod, index, decay, hold, attack, feedback) =
    2 * ma.PI * os.lf_sawpos(fc) + modSig * depth * shape
with {
    fc = min(f * car, ma.SR * 0.40);
    fm = min(f * mod, ma.SR * 0.40);
    depth = min(index, max(0, (ma.SR * 0.45 - fc) / fm - 1));
    shape = en.adsr(attack, decay, hold, env_r, gate) * (0.25 + 0.75 * gain) * (1 - v_fm + v_fm*gain*gain);
    modSig = os.osc(fm) : (+ ~ *(feedback));
};
phaseA = phase(freq, a_car, a_mod, a_idx, a_dec, a_sus, a_atk, a_fb);
freqB = freq * pow(2, b_det / 1200);
phaseB = phase(freqB, b_car, b_mod, b_idx, b_dec, b_sus, 0.002, 0);
coupling = min(cross, max(0, ma.SR * 0.42 / max(freq * a_car, freqB * b_car) - 1)) : si.smoo;
harmonicMix(p,h,f) = sin(p)*(1-h*0.27) + sin(2*p)*h*0.42*min(1,max(0,(ma.SR*0.4/f-2)/2));
a = harmonicMix(phaseA + (algo == 2)*coupling*sin(phaseB), a_harm, freq*a_car) * a_mix;
b = harmonicMix(phaseB + (algo == 1)*coupling*sin(phaseA), b_harm, freqB*b_car) * b_mix;
amp = 0.48 * en.adsr(env_a, env_d, env_s, env_r, gate) * gain;
voice(pan) = (a * sqrt((1 - pan) / 2) + b * sqrt((1 + pan) / 2))
             : fi.lowpass(2, min(cut, ma.SR * 0.42)) : *(amp);

process = voice(-spread), voice(spread);
effect = ely.fx;
