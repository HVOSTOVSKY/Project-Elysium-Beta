declare name "Тартар";
declare kind "Морфинг волн и FM-бас";
declare description "Табличный бас: унисон, вабл в сетке, насос доли и 808 со сбросом высоты. Саб не проходит дисторшн.";
import("stdfaust.lib");
ely = library("ely.lib");
freq = hslider("freq[hide:1]", 440, 20, 20000, 0.01);
gain = hslider("gain[hide:1]", 0.8, 0, 1, 0.001);
gate = button("gate[hide:1]");

fm = hslider("fm[n:Глубина FM][g:Источник][o:10]", 3.5, 0, 12, 0.01);
ratio = hslider("ratio[n:Отношение FM][g:Источник][o:11]", 2.0, 0.5, 12, 0.01);
carrier = hslider("carrier[n:Высота корпуса][g:Источник][o:12][u:пт]", 0,-12,24,0.1);
edge = hslider("edge[n:Пила в слое][g:Источник][o:13]", 0.26,0,1,0.001);
width = hslider("width[n:Стереоверх][g:Источник][o:14]", 0.32,0,1,0.001);
detune = hslider("detune[n:Расстройка][g:Источник][o:15][u:цент]", 11,0,55,0.1);
noise = hslider("noise[n:Шум][g:Источник][o:16]", 0,0,1,0.001);
a_bank = nentry("a_bank[n:Таблица][g:Осц A][o:0][menu:0=Основная;1=ШИМ;2=Синхронизация;3=FM;4=Складка;5=Гармоники;6=Форманта;7=Металл]", 0,0,7,1);
a_uni = nentry("a_uni[n:Унисон][g:Осц A][o:0]", 1,1,7,1);
a_mix = hslider("a_mix[n:Доля таблицы][g:Осц A][o:1]", 0,0,1,0.001);
a_pos = hslider("a_pos[n:Позиция волны][g:Осц A][o:2]", 0.58,0,1,0.001);
a_warp = hslider("a_warp[n:Изгиб фазы][g:Осц A][o:3]", 0,-1,1,0.001);
a_pm = hslider("a_pm[n:Фаза от B][g:Осц A][o:4]", 0,0,1,0.001);
a_ring = hslider("a_ring[n:Кольцо от B][g:Осц A][o:5]", 0,0,1,0.001);
b_bank = nentry("b_bank[n:Таблица][g:Осц B][o:5][menu:0=Основная;1=ШИМ;2=Синхронизация;3=FM;4=Складка;5=Гармоники;6=Форманта;7=Металл]", 2,0,7,1);
b_uni = nentry("b_uni[n:Унисон][g:Осц B][o:5]", 1,1,7,1);
b_lvl = hslider("b_lvl[n:Уровень B][g:Осц B][o:6]", 0,0,1,0.001);
b_pos = hslider("b_pos[n:Позиция волны][g:Осц B][o:7]", 0.22,0,1,0.001);
b_semi = hslider("b_semi[n:Полутоны][g:Осц B][o:8][u:пт]", 0,-24,24,0.1);
b_fine = hslider("b_fine[n:Расстройка B][g:Осц B][o:9][u:цент]", 0,-85,85,0.1);
b_warp = hslider("b_warp[n:Изгиб фазы][g:Осц B][o:9]", 0,-1,1,0.001);
sub = hslider("sub[n:Чистый саб][g:Выход][o:70]", 0.42,0,1,0.001);
oct = nentry("oct[n:Октава саба][g:Выход][o:71]", 0,-2,0,1);
body = hslider("body[n:Средний слой][g:Выход][o:72]", 0.76,0,1,0.001);
mode = nentry("mode[n:Режим саба][g:Выход][o:73][menu:0=Бас;1=808]", 0,0,1,1);
drop = hslider("drop[n:Сброс высоты][g:Выход][o:74][u:пт]", 0,0,36,0.1);
drop_t = hslider("drop_t[n:Время сброса][g:Выход][o:75][u:с][log]", 0.09,0.008,1.2,0.001);
drive = hslider("drive[n:Насыщение][g:Корпус][o:20]", 0.55,0,1,0.001);
fold = hslider("fold[n:Складка][g:Корпус][o:21]", 0.27,0,1,0.001);
cut = hslider("cut[n:Срез][g:Корпус][o:22][u:Гц][log]", 1800,80,18000,1);
res = hslider("res[n:Резонанс][g:Корпус][o:23]", 0.38,0,1,0.001);
form = hslider("form[n:Форманты][g:Резонаторы][o:30]", 0.43,0,1,0.001);
f1 = hslider("f1[n:Полоса 1][g:Резонаторы][o:31][u:Гц][log]", 390,110,2200,1);
f2 = hslider("f2[n:Полоса 2][g:Резонаторы][o:32][u:Гц][log]", 1500,250,5600,1);
comb = hslider("comb[n:Гребень][g:Резонаторы][o:33]", 0.15,0,0.8,0.001);
metal = hslider("metal[n:Зубцы гребня][g:Резонаторы][o:34][u:Гц][log]", 460,100,1800,1);
sync = nentry("sync[n:Сетка][g:Движение][o:39][menu:0=Герцы;1=1/1;2=1/2;3=1/4;4=1/8;5=1/16;6=1/8T]", 0,0,6,1);
rate = hslider("rate[n:Скорость][g:Движение][o:40][u:Гц][log]", 3.2,0.08,28,0.01);
shape = nentry("shape[n:Форма][g:Движение][o:41][menu:0=Синус;1=Рамп;2=Ступени;3=Импульс;4=Зуб]", 2,0,4,1);
cut_lfo = hslider("cut_lfo[n:→ Срез][g:Движение][o:42][u:окт]", 1.8,0,5,0.01);
fm_lfo = hslider("fm_lfo[n:→ FM][g:Движение][o:43]", 1.4,0,7,0.01);
form_lfo = hslider("form_lfo[n:→ Формант][g:Движение][o:44][u:окт]", 0.8,0,3,0.01);
gate_mix = hslider("gate_mix[n:Ритмическое глушение][g:Движение][o:45]", 0.12,0,1,0.001);
morph_lfo = hslider("morph_lfo[n:→ позиция волн][g:Движение][o:46]", 0,0,1,0.001);
pump = hslider("pump[n:Насос корпуса][g:Движение][o:47]", 0,0,1,0.001);
pump_sub = hslider("pump_sub[n:Насос саба][g:Движение][o:48]", 0.15,0,1,0.001);
pump_div = nentry("pump_div[n:Доля насоса][g:Движение][o:49][menu:0=1/1;1=1/2;2=1/4;3=1/8]", 2,0,3,1);
l2_sync = nentry("l2_sync[n:Сетка 2][g:Движение 2][o:60][menu:0=Герцы;1=1/1;2=1/2;3=1/4;4=1/8;5=1/16;6=1/8T]", 0,0,6,1);
l2_rate = hslider("l2_rate[n:Скорость 2][g:Движение 2][o:61][u:Гц][log]", 2,0.08,28,0.01);
l2_shape = nentry("l2_shape[n:Форма 2][g:Движение 2][o:62][menu:0=Синус;1=Рамп;2=Ступени;3=Импульс;4=Зуб]", 0,0,4,1);
l2_pos = hslider("l2_pos[n:→ Позиция][g:Движение 2][o:63]", 0,0,1,0.001);
l2_cut = hslider("l2_cut[n:→ Срез 2][g:Движение 2][o:64][u:окт]", 0,0,4,0.01);
l2_drv = hslider("l2_drv[n:→ Перегруз][g:Движение 2][o:65]", 0,0,1,0.001);
dist = nentry("dist[n:Дисторшн][g:Корпус][o:24][menu:0=Мягкий;1=Клип;2=Прореживание]", 0,0,2,1);
slam = hslider("slam[n:Транзиент][g:Громкость][o:50]", 0.25,0,1,0.001);
env_a = hslider("env_a[n:Атака][g:Громкость][o:51][u:с][log]", 0.004,0.001,3,0.001);
env_d = hslider("env_d[n:Спад][g:Громкость][o:52][u:с][log]", 0.19,0.005,5,0.001);
env_s = hslider("env_s[n:Удержание][g:Громкость][o:53]", 0.74,0,1,0.001);
env_r = hslider("env_r[n:Затухание][g:Громкость][o:54][u:с][log]", 0.12,0.003,6,0.001);
glide = hslider("glide[n:Глиссандо][g:Громкость][o:55][u:с]", 0,0,1.5,0.001);

rp = os.lf_sawpos(rate);
movement = ba.selectn(4,shape,0.5+0.5*os.osc(rate),1-rp,ba.selectn(4,min(3,int(rp*4)),0.05,0.86,0.38,1),rp < 0.42) : si.smoo;
hit = en.adsr(0.001, 0.065, 0, 0.02, gate);
env = en.adsr(env_a,env_d,env_s,env_r,gate);
safe(f) = min(ma.SR*0.43,max(25,f));
hz = safe(freq*pow(2,(carrier+hit*slam*5)/12));
osc(f) = sin(2*ma.PI*os.lf_sawpos(f) + os.osc(m)*idx)
with {
  m = safe(f*ratio);
  idx = min(fm + fm_lfo * movement + slam*hit*4,max(0,(ma.SR*0.45-f)/m - 1));
};
harmonic(n, frame) = ba.selectn(4, frame,
    n == 1, ((n % 2) * (1 - 2 * (int(n/2) % 2))) / float(n*n),
    (n % 2) / float(n), (1 - 2 * ((n + 1) % 2)) / float(n));
morph(p, phase, bandwidth) = sum(i, 8,
    sin(2*ma.PI*(i+1)*phase) * ca(i+1)
       * min(1,max(0,(ma.SR*0.46 / bandwidth - (i+1))/2))) * 0.78
with {
    x = min(3,max(0,p*3));
    a = int(x);
    ca(n) = harmonic(n,a)*(1-(x-a)) + harmonic(n,min(3,a+1))*(x-a);
};
phasewarp(p, amount) = p + amount*p*(1-p);
shape_wave(x) = ma.tanh((x * (1+drive*8)) + fold * sin(x*9)) / (1+drive*0.65);
cf = safe(cut * pow(2,(movement-0.45)*cut_lfo + hit*slam));
reson(f,x) = fi.svf.bp(safe(f * pow(2,(movement-0.35)*form_lfo)),3.3,x);
channel(dir) = (shaped + form * reson(f1,shaped)*0.7 + form * reson(f2,shaped)*0.55)
  : fi.highpass(2,95) : *(body)
with {
  h = safe(hz * pow(2,dir*width*detune/1200));
  legacy = (1-edge)*osc(h) + edge*0.65*os.sawtooth(h*1.001);
  bh = safe(h * pow(2,(b_semi + b_fine/100)/12));
  waveB = morph(b_pos - (movement-0.5)*morph_lfo, phasewarp(os.lf_sawpos(bh),b_warp),
                bh*(1+abs(b_warp)));
  depth = (a_pm : si.smoo) * min(0.32, ma.SR*0.09/(8*bh));
  aPhase = phasewarp(os.lf_sawpos(h),a_warp) + depth*waveB;
  waveA = morph(a_pos + (movement-0.5)*morph_lfo,aPhase,h*(1+abs(a_warp))+bh*8*depth);
  blendA = a_mix : si.smoo;
  blendB = b_lvl : si.smoo;
  ring = a_ring : si.smoo;
  source = (legacy*(1-blendA) + waveA*blendA*(1-ring+ring*waveB)
               + waveB*blendB) / (1 + blendB*0.55);
  clipped = shape_wave(source);
  delay = min(1022,max(1,ma.SR / (metal*(1.0 + width*dir*0.08 + movement*0.21))));
  shaped = fi.svf.lp(cf,0.7+res*8,clipped + comb * de.fdelay(1024,delay,clipped));
};
center = os.osc(safe(freq*pow(2,oct))) * sub * 0.8;
amp = gain * env * (1-gate_mix*(1-movement)) * 0.42;
process = ma.tanh((channel(-1)+center)*amp), ma.tanh((channel(1)+center)*amp);
effect = ely.fx;
