const voiceCall = (action,data={})=>api("voice",{},{...data,action});
const V={mode:"say",engine:"zonos",voice:"eliza",text:studioStore("text")||"",source:null,sample:null,
  job:studioStore("voiceJob"),timer:0,transcript:"",name:"",busy:false,note:""};
async function readStudioAudio(file,max){
  if(!file || file.size>64000000) throw Error("Выбери аудиофайл до 64 МБ");
  const ctx=new (window.AudioContext||window.webkitAudioContext)();
  try {
    const buffer=await ctx.decodeAudioData(await file.arrayBuffer());
    if(buffer.duration<1||buffer.duration>max) throw Error("Выбери от 1 до "+max+" секунд");
    const offline=new OfflineAudioContext(1,Math.round(buffer.duration*24000),24000);
    const src=offline.createBufferSource(); src.buffer=buffer; src.connect(offline.destination); src.start();
    const pcm=(await offline.startRendering()).getChannelData(0);
    let peak=0,clip=0;
    for(const x of pcm){ peak=Math.max(peak,Math.abs(x)); if(Math.abs(x)>=.999) clip++; }
    if(peak<.001) throw Error("Почти тишина. Проверь микрофон.");
    return {name:file.name,pcm,info:buffer.duration.toFixed(1)+" с · пик "+(20*Math.log10(peak)).toFixed(1)+" дБ"+
      (clip>pcm.length*.001?" · есть перегруз":peak<.03?" · тихо":""),peak};
  } finally {await ctx.close();}
}
function wav64(pcm, gain=1) {
  const buf=new ArrayBuffer(44+pcm.length*2), view=new DataView(buf);
  const write=(i,str)=>[...str].forEach((v,j)=>view.setUint8(i+j,v.charCodeAt(0)));
  write(0,"RIFF"); write(8,"WAVEfmt "); write(36,"data");
  for(const [i,n] of [[4,buf.byteLength-8],[16,16],[24,24000],[28,48000],[40,buf.byteLength-44]]) view.setUint32(i,n,true);
  for(const [i,n] of [[20,1],[22,1],[32,2],[34,16]]) view.setUint16(i,n,true);
  pcm.forEach((x,i)=>view.setInt16(44+i*2,Math.round(Math.max(-1,Math.min(1,x*gain))*32767),true));
  let bytes=""; for(let i=0;i<buf.byteLength;i+=16384) bytes+=String.fromCharCode(...new Uint8Array(buf,i,Math.min(16384,buf.byteLength-i)));
  return btoa(bytes);
}
async function voiceFile(field,file){
  if(!file)return;
  try{
    const audio=await readStudioAudio(file,field==="source"?120:30);
    V[field]=audio;
    if(field==="sample"){V.name=file.name; V.transcript="";}
    else {V.start=0; V.end=audio.pcm.length/24000; V.normalize=false;}
    if(S.tab==="voice")render();
  }catch(e){toast(e.message,true);}
}
function voiceSlice(preview=false){
  const a=V.source, end=preview?Math.min(V.start+8,V.end):V.end;
  if(!a||!(V.start>=0 && end-V.start>=.5 && end<=a.pcm.length/24000+.001)) throw Error("Проверь границы фрагмента");
  const samples=a.pcm.subarray(Math.round(V.start*24000),Math.round(end*24000));
  let peak=0;
  if(V.normalize){
    for(const x of samples) peak=Math.max(peak,Math.abs(x));
    if(peak<.001) throw Error("В выбранном фрагменте почти тишина");
  }
  return wav64(samples,V.normalize ? .89125/peak : 1);
}
function voiceAudition(){
  try{
    const player=new Audio("data:audio/wav;base64,"+voiceSlice());player.controls=true;
    studioPlayer(player,"source",V.source.name);
  }catch(e){toast(e.message,true);}
}
async function voiceSample(button,save){
  if(!V.sample)return toast("Выбери образец",true);
  button.disabled=true;
  try{
    const r=await voiceCall(save?"save_sample":"transcribe_sample",{sample:wav64(V.sample.pcm),sample_name:V.name,sample_text:V.transcript});
    if(save){V.voice=r.key;V.mode="say";V.sample=null;toast("Голос сохранён");}
    else V.transcript=r.text;
    if(S.tab==="voice")render();
  }catch(e){toast(e.message,true);}finally{button.disabled=false;}
}
async function submitVoice(preview){
  if(V.busy)return;
  V.busy=true;
  try{
    const params={voice:V.voice,engine:V.engine};
    if(V.mode==="say"){
      params.text=preview?Array.from(V.text).slice(0,90).join(""):V.text;
      if(!params.text.trim())throw Error("Введи текст");
    }else{params.source=voiceSlice(preview);params.source_name=V.source.name;}
    const r=await voiceCall(V.mode,params);
    V.job=r.job; studioStore("voiceJob",V.job); V.note="Запрос принят";
    if(S.tab==="voice")render();
  }catch(e){toast(e.message,true);}finally{V.busy=false;}
}
async function pollVoice(){
  clearTimeout(V.timer);
  const id=V.job;
  if(!id||S.tab!=="voice")return;
  try{
    const j=await voiceCall("job",{job:id});
    if(V.job!==id)return;
    if(j.state!=="идёт"){
      V.note=j.error||"Готово"; V.job=null;studioStore("voiceJob",null);
      if(S.tab==="voice")render();return;
    }
    V.note=j.position?"В очереди · "+j.position:"Обработано частей · "+j.done+" из "+j.total;
  }catch(e){
    V.note=e.message;
    if(e.status===400){V.job=null;studioStore("voiceJob",null);if(S.tab==="voice")render();return;}
  }
  if($("#voiceNote"))$("#voiceNote").textContent=V.note;
  V.timer=setTimeout(pollVoice,2500);
}
async function viewVoice(){
  if(!S.me.owner)return "";
  const [catalog,{items}]=await Promise.all([voiceCall("voices"),voiceCall("list")]);
  const modes=[["say","Текст"],["revoice","Revoice"],["sample","Голоса"]];
  const cosy=catalog.engines.some(e=>e.key==="cosyvoice"&&e.available);
  const rv=V.mode==="revoice", sample=V.mode==="sample";
  const voices=catalog.voices.filter(v=>!rv&&V.engine!=="cosyvoice"||v.key==="eliza"||v.key.startsWith("saved:"));
  if(!voices.some(v=>v.key===V.voice)) V.voice=voices[0]?.key||"";
  afterHooks.push(pollVoice);
  return `<div class="seg">${modes.map(([k,t])=>`<button class="${V.mode===k?"on":""}" onclick="V.mode='${k}';render()">${t}</button>`).join("")}</div>
    <section class="card stack">
    ${sample?`<h2>Новый голос</h2><p class="muted">Чистая речь без музыки, лучше 10–20 секунд.</p>
      <label class="btn voice-file">${V.sample?"Заменить файл":"Выбрать образец"}<input class="field" type="file" accept="audio/*" onchange="voiceFile('sample',this.files[0])"></label>
      ${V.sample?`<p>${esc(V.sample.info)}</p><input class="field" aria-label="Имя голоса" value="${esc(V.name)}" oninput="V.name=this.value">
      <button class="btn ghost" onclick="voiceSample(this,false)">Расшифровать</button>
      <textarea class="field" aria-label="Точный текст образца" placeholder="Точный текст образца" oninput="V.transcript=this.value">${esc(V.transcript)}</textarea>
      <button class="btn wide" onclick="voiceSample(this,true)">Сохранить голос</button>`:""}`:
      `${rv?`<h2>Замена голоса</h2><p class="muted">CosyVoice3 · до двух минут речи. Длинные записи разделим по паузам.</p>
      <label class="btn voice-file">${V.source?"Заменить файл":"Выбрать запись"}<input class="field" type="file" accept="audio/*" onchange="voiceFile('source',this.files[0])"></label>
      ${V.source?`<p>${esc(V.source.name)} · ${esc(V.source.info)}</p>
      <div class="grid2"><label>Начало, с<input type="number" class="field" step=".1" value="${V.start}" onchange="V.start=Number(this.value)"></label>
      <label>Конец, с<input type="number" class="field" step=".1" value="${V.end}" onchange="V.end=Number(this.value)"></label></div>
      <label><input type="checkbox" ${V.normalize?"checked":""} onchange="V.normalize=this.checked"> Выровнять пик до −1 дБ</label>
      <button class="btn ghost" onclick="voiceAudition()">Слушать фрагмент</button>`:""}`:
      `<textarea class="field" rows="6" maxlength="20000" aria-label="Что произнести?" placeholder="Что произнести?" oninput="V.text=this.value;studioStore('text',V.text)">${esc(V.text)}</textarea>
      <select class="field" aria-label="Движок" onchange="V.engine=this.value;render()">${catalog.engines.filter(e=>e.available).map(e=>`<option value="${esc(e.key)}" ${e.key===V.engine?"selected":""}>${esc(e.title)}</option>`).join("")}</select>`}
      <label class="f">Голос<select class="field" onchange="V.voice=this.value">${voices.map(v=>`<option value="${esc(v.key)}" ${v.key===V.voice?"selected":""}>${esc(v.title)}</option>`).join("")}</select></label>
      ${rv&&!cosy?"CosyVoice3 недоступен":`<div class="row"><button class="btn ghost" onclick="submitVoice(true)">Проба · ${rv?"8 с":"90 знаков"}</button>
      <button class="btn grow" onclick="submitVoice(false)">${rv?"Заменить":"Озвучить"}</button></div>`}`}
    <p id="voiceNote" role="status">${esc(V.note)}</p></section>${queueBox()}<h2>Мои записи</h2>
    ${items.map(i=>`<article class="card stack"><strong>${esc(i.voice_title)} · ${Number(i.seconds)} с</strong>
      <p>${esc(clip(i.text,140))}</p><div class="row"><button class="btn ghost grow" onclick="studioListen(this,'voice',${J(i.id)})">Слушать</button>
      <button class="btn grow" onclick="shareMedia(this,{kind:'voice',id:${J(i.id)}})">В чат</button></div></article>`).join("")}`;
}
