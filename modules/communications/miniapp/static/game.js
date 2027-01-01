"use strict";

let gameEpoch = 0;
let gameRequest = 0;
const moveDrafts = new Map();

function campaignDrafts(key, state) {
  const previous=moveDrafts.get(key);
  if (previous && previous.created === state.created_at) return previous.moves;
  const moves=new Map();
  moveDrafts.set(key, {created:state.created_at, moves, checks:new Map()});
  return moves;
}

function gameStrings() {
  return miniGame;
}

function gameNode(parent, tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined) node.textContent = String(text);
  parent.append(node);
  return node;
}

function gameButton(parent, label, cb, cls = "gm-btn") {
  const btn = gameNode(parent,"button",cls,label);
  btn.type = "button";
  btn.onclick = async () => {
    if (btn.disabled) return;
    btn.disabled = true;
    try { await cb(); }
    catch (e) { toast(e.message, true); }
    finally { btn.disabled = false; }
  };
  return btn;
}

function storyMode(form, draft) {
  const modes=gameNode(form,"div","gm-row");
  const label=gameNode(form,"label","gm-objective",mini.gm_story_objective);
  const objective=gameNode(label,"input");
  objective.name="objective";
  objective.maxLength=1600;
  objective.value=draft.objective || "";
  objective.oninput=()=>{draft.objective=objective.value;};
  const free=gameButton(modes,mini.gm_story_free,()=>select(true));
  const goal=gameButton(modes,mini.gm_story_goal,()=>select(false));
  function select(isFree){
    draft.freeplay=isFree;
    free.setAttribute("aria-pressed", String(isFree));
    goal.setAttribute("aria-pressed", String(!isFree));
    label.hidden=isFree;
    objective.required=!isFree;
    objective.disabled=isFree;
  }
  select(draft.freeplay!==false);
}

function castNotice(parent,setup) {
  const note=gameNode(parent,"div","muted");
  gameNode(note,"p","",setup.consent);
  gameNode(note,"small","",[mini.gm_style,mini.gm_tags,mini.gm_lore].join(" · "));
  return note;
}

function storyOptions(form, draft, groups, setup) {
  const settings=gameNode(form,"details","gm-more");
  gameNode(settings,"summary","",mini.gm_setup);
  const options=gameNode(settings,"div","gm-setup");
  function select(key,title,choices) {
    const field=gameNode(gameNode(options,"label","",title),"select");
    field.name=key;
    for(const [value,label] of Object.entries(choices)) field.add(new Option(label,value));
    field.value=draft[key];
    field.onchange=()=>{draft[key]=field.value; syncCast();};
  }
  const choices=rows=>Object.fromEntries(rows.map(item=>[item.key,item.label]));
  select("style",mini.gm_style,{"":mini.gm_default,...choices(setup.presets)});
  select("people",mini.gm_cast,choices(setup.people_modes));
  const row=gameNode(options,"label","gm-model");
  const checkbox=gameNode(row,"input");
  checkbox.type="checkbox";
  checkbox.name="model_cast";
  checkbox.checked=!!draft.model_cast;
  checkbox.onchange=()=>{draft.model_cast=checkbox.checked; syncCast();};
  gameNode(row,"span","",mini.gm_cast_model);
  const warning=castNotice(options,setup);
  function syncCast() {
    row.hidden=draft.people==="none";
    if(row.hidden) draft.model_cast=checkbox.checked=false;
    warning.hidden=!draft.model_cast;
  }
  syncCast();
  const travel=gameNode(options,"label","gm-model");
  const routes=gameNode(travel,"input");
  routes.type="checkbox";
  routes.name="routes";
  routes.checked=draft.map_free===false;
  routes.onchange=()=>{draft.map_free=!routes.checked;};
  gameNode(travel,"span","",setup.routes);
  const lore=gameNode(gameNode(options,"label","",mini.gm_lore),"textarea");
  lore.name="facts";
  lore.maxLength=6000;
  lore.placeholder=mini.gm_lore_hint;
  lore.value=draft.facts.join("\n");
  lore.oninput=()=>{draft.facts=lore.value.split("\n").map(v=>v.trim()).filter(Boolean);};
  function toggleGroups(field,title,groups,exclusive=[]) {
    const panel=gameNode(options,"details","gm-more");
    const heading=gameNode(panel,"summary");
    const buttons=new Map();
    function refresh(){
      const selected=draft[field];
      heading.textContent=title+(selected.length?" · "+selected.length:"");
      for(const [key,button] of buttons) button.setAttribute("aria-pressed",String(selected.includes(key)));
    }
    for(const group of groups) {
      gameNode(panel,"h4","",group.title);
      const list=gameNode(panel,"div","gm-row gm-options");
      for(const {key,label} of group.items) {
        const button=gameButton(list,label,()=>{
          const selected=draft[field];
          const family=exclusive.find(keys=>keys.includes(key))||[];
          draft[field]=selected.includes(key)
            ? selected.filter(k=>k!==key)
            : [...selected.filter(k=>!family.includes(k)),key];
          refresh();
        });
        button.dataset.choice=key;
        buttons.set(key,button);
      }
    }
    refresh();
  }
  toggleGroups("conduct",setup.narration,setup.conduct,setup.exclusive);
  toggleGroups("themes",mini.gm_tags,groups);
}

function gameWizard(root, t, groups, setup) {
  const draft = {people:"none",style:"",facts:[],themes:[],conduct:[],map_free:true};
  function draw(i) {
    root.replaceChildren();
    const form = gameNode(root, "form", "gm-card gm-wizard");
    const pages = [["title","world","era"],["story","tone"],["hero"]];
    const metadata = {title:[6,120],era:[86,120],world:[2,800],story:[3,1600],tone:[5,120],hero:[4,400]};
    gameNode(form,"small","eyebrow caps", t[50]+"  /  "+(i+1)+" · 3");
    gameNode(form,"h2","", t[[2,3,4][i]]);
    for (const key of pages[i]) {
      const [index,limit] = metadata[key];
      const label = gameNode(form,"label","", t[index]);
      const field = gameNode(label, ["world","story"].includes(key) ? "textarea" : "input", "");
      field.name = key;
      field.maxLength = limit;
      field.value = draft[key] || "";
      field.oninput = () => { draft[key] = field.value; };
      if (key==="era" || key==="tone") {
        const choices=key==="era"?setup.eras:setup.tones;
        const list=gameNode(label,"datalist");
        list.id="gm-wizard-"+key;
        field.setAttribute("list",list.id);
        for(const text of Object.values(choices)) list.append(new Option(text,text));
        field.value=Object.hasOwn(choices,draft[key])?choices[draft[key]]:(draft[key]||"");
        field.oninput=()=>{
          draft[key]=Object.keys(choices).find(k=>choices[k]===field.value) || field.value;
        };
      }
      if (key==="hero") field.placeholder=t[67];
      if (key==="era") field.placeholder=t[87];
      if (key==="tone") field.placeholder=t[68];
    }
    if(i===1) {
      storyMode(form,draft);
      storyOptions(form,draft,groups,setup);
    }
    if(i===2 && draft.model_cast) castNotice(form,setup);
    const nav = gameNode(form,"div","gm-row");
    gameButton(nav,t[8],()=> i ? draw(i-1) : gameView());
    const submit = gameNode(nav,"button","btn",t[i===2 ? 9 : 7]);
    form.onsubmit = async event => {
      event.preventDefault();
      if (i===1 && !draft.freeplay && !draft.objective?.trim()) {
        form.elements.objective.focus();
        return;
      }
      if (i<2) return draw(i+1);
      if (submit.disabled) return;
      const epoch=gameEpoch;
      submit.disabled=true;
      try {
        const data=await api("g_start",{},{...draft,objective:draft.freeplay?"":draft.objective});
        if (!data.party || data.error) throw new Error(t[53]);
        if (epoch===gameEpoch && root.isConnected) await gameView(data.party);
      } catch(e) { toast(e.message==="cast_unavailable"?mini.gm_cast_error:e.message,true); }
      finally { submit.disabled=false; }
    };
  }
  draw(0);
}

async function timedGameApi(name, query, body, ms) {
  const controller=new AbortController();
  const timeout=setTimeout(()=>controller.abort(),ms);
  try { return await api(name,query,body,controller.signal); }
  finally { clearTimeout(timeout); }
}

async function gameView(key="", section=10, hero="", opened=[], reply="", snapshot=null, receipt=null) {
  const root=document.getElementById("view");
  if (!root) return;
  const request=++gameRequest;
  const t=gameStrings();
  root.classList.add("gm-view");
  root.inert=true;
  const checks=moveDrafts.get(key)?.checks;
  // A polled snapshot only describes the receipt sent with that request.
  const check=receipt ?? (snapshot ? null : hero ? checks?.get(hero) : checks?.values().next().value);
  let s;
  try {
    const query=key?{party:key,hero}:{};
    if (check) query.receipt=check.id;
    s=snapshot ?? await timedGameApi("game",query,null,15000);
  } catch(error) {
    if (request!==gameRequest || !root.isConnected) return;
    if (!root.childElementCount) gameButton(root,"↻ "+t[17],()=>gameView(key,section,hero));
    throw error;
  } finally {
    if (request===gameRequest) root.inert=false;
  }
  if (request!==gameRequest || !root.isConnected) return;
  // Keep the displayed sheet usable if a replacement fails to load.
  const epoch=++gameEpoch;
  root.removeAttribute("aria-busy");
  root.replaceChildren();
  S.party=key;
  const node=gameNode, button=gameButton;
  const row=p=>node(p,"div","gm-row");
  const card=(p,title)=>{
    const c=node(p,"section","gm-card");
    if (title) node(c,"h3","",title);
    return c;
  };
  const top=row(root);
  if (!key) {
    const visible=new Set((s.parties||[]).map(item=>item.key));
    for (const id of moveDrafts.keys()) if (!visible.has(id)) moveDrafts.delete(id);
    node(top,"h2","",t[0]);
    button(top,"＋ "+t[1],()=>gameWizard(root,t,s.themes||[],s.setup),"btn");
    for (const item of s.parties || []) {
      if (item.unavailable===true) {
        const show=()=>gameView(item.key,10,moveDrafts.get(item.key)?.hero || "",[],"",item);
        const b=button(root,"",show,"gm-card gm-party");
        node(b,"span","eyebrow",item.key);
        node(b,"strong","",item.title);
        node(b,"span","","↻ "+t[17]);
        continue;
      }
      const b=button(root,"",()=>gameView(item.key),"gm-card gm-party");
      node(b,"span","eyebrow", item.time+" · "+t[35]+" "+item.turn);
      node(b,"strong","",item.title);
      node(b,"span","", [item.hero,item.here].filter(Boolean).join(" · "));
    }
    if (!s.parties?.length) node(root,"p","muted",t[36]);
    return;
  }
  button(top,"‹ "+t[0],()=>gameView());
  let refreshHero=hero;
  const refresh=button(top,"↻ "+t[17],()=>gameView(key,section,refreshHero));
  if (s.unavailable===true) {
    node(root,"p","",s.title).setAttribute("role","status");
    return;
  }
  if (s.error || !s.hero) {
    if (s.error==="missing") moveDrafts.delete(key);
    return void node(root,"p","",t[53]);
  }
  const sim=s.simulation || {}, h=s.hero, allowed=s.actions || [];
  const drafts=campaignDrafts(key,s);
  const session=moveDrafts.get(key);
  session.hero=h.name;
  const receipts=session.checks;
  if (check && receipts.get(check.hero)===check && s.revision>check.revision) {
    receipts.delete(check.hero);
    if (s.move_revision===check.revision+1) {
      if (check.action==="say" && drafts.get(check.hero)?.trim()===check.text) drafts.delete(check.hero);
      if (!check.accepted) toast(mini.gm_move_saved);
    } else {
      toast(mini.gm_move_changed,true);
    }
  }
  // The gateway can lose a receipt before commit, or a scene can finish at
  // the same revision. Never replay the player's action in either case.
  let sceneWatch=0;
  function followScene(target, pending) {
    const watch=++sceneWatch;
    const until=pending?.until ?? Date.now()+120000;
    // A failed navigation leaves this sheet in place. Pause while loading,
    // and retire the watch only when the sheet or its receipt is replaced.
    const current=()=>watch===sceneWatch && epoch===gameEpoch && root.isConnected &&
      S.party===key && (!pending || receipts.get(pending.hero)===pending);
    const visible=()=>section===10 && !document.hidden && !root.inert && !busy;
    const query={party:key,hero:target};
    if (pending) query.receipt=pending.id;
    async function poll(delay) {
      if (!current() || Date.now()>=until) return;
      if (visible()) {
        let state;
        try {
          state=await timedGameApi("game",query,null,8000);
        } catch (error) {
          if (error.status && error.status<500 && ![408,429].includes(error.status)) return;
        }
        if (!current()) return;
        if (state && (state.error || state.created_at!==s.created_at)) return;
        const updated=state?.revision>s.revision ||
          (s.scene_retry && state?.revision===s.revision && state.narration && !state.scene_retry);
        if (visible() && updated && state.hero && Number.isInteger(state.revision)) {
          const field=root.querySelector("[data-gm-move]");
          const cursor=field && field===document.activeElement && [field.selectionStart,field.selectionEnd];
          await gameView(key,section,target,[],"",state,pending);
          const next=root.querySelector("[data-gm-move]");
          if (cursor && next && next.value===field.value) {
            next.focus({preventScroll:true});
            next.setSelectionRange(...cursor);
          }
          return;
        }
      }
      const next=Math.min(15000,delay*2);
      if (current() && Date.now()+next<until) schedule(next);
    }
    function schedule(delay) {
      setTimeout(()=>poll(delay).catch(error=>{if(current()) toast(error.message,true);}),delay);
    }
    schedule(1000);
  }
  let busy=false;
  async function act(action,params={}) {
    if (busy || body.inert || root.inert || !root.isConnected || epoch!==gameEpoch) return;
    busy=true;
    const pending=[...root.querySelectorAll("button:enabled,input:enabled,textarea:enabled,select:enabled")];
    pending.forEach(control=>{control.disabled=true;});
    root.setAttribute("aria-busy","true");
    const submitted=action==="say" || action==="choice";
    const retry=action==="retry_narration";
    let accepted=false, turn;
    try {
      if (submitted && Number.isFinite(s.created_at)) {
        turn=receipts.get(h.name);
        if (!turn || turn.action!==action || turn.revision!==s.revision || turn.text!==params.text) {
          const id=Array.from(crypto.getRandomValues(new Uint8Array(16)), b=>b.toString(16).padStart(2,"0")).join("");
          turn={id,action,hero:h.name,revision:s.revision,text:params.text};
          receipts.set(h.name,turn);
        }
        turn.until=Date.now()+120000;
        params={...params,move_id:turn.id,created:s.created_at};
      }
      const byHero=action.startsWith("table_") || action.startsWith("pet ") ||
        action.startsWith("workshop_") || [
          "say","choice","bank_move","broadcast_move","social_move","handoff_move",
          "shop_buy","sell_item","membership_move","crisis_move","home_move","history_sync",
          "choice_card","clinic","clinic_wait","leisure","use","wear","unwear"
        ].includes(action);
      const payload={...params,hero:byHero?h.name:hero,action,party:key,revision:s.revision};
      const result=(turn || retry) ? await timedGameApi("game_action",{},payload,30000) :
        await api("game_action",{},payload);
      if (result.error) throw new Error(result.error);
      if (submitted && (result.queued===true || result.revision!==s.revision+1 ||
          (result.created_at!=null && result.created_at!==s.created_at)))
        throw new Error(mini.read_failed);
      accepted=true;
      const current=submitted && receipts.get(h.name)===turn && root.isConnected &&
        epoch===gameEpoch && !root.inert;
      // A second client may already have undone this move. Keep the original
      // draft until the refreshed history confirms this exact receipt.
      if (current && turn) turn.accepted=true;
      if (current && action==="say") {
        if (!turn && drafts.get(h.name)?.trim()===params.text) drafts.delete(h.name);
        const input=body.querySelector("[data-gm-move]");
        if (input && input.value.trim()===params.text) input.value="";
      }
      const refocus=s.combat || ["combat_start","turn_undo","turn_rewrite"].includes(action) || action.startsWith("encounter ");
      const assistantAction=action.startsWith("table_");
      const renamed=action==="records" ? result.selected :
        action==="edit" && ["surname","rename","identity","sex"].includes(params.op) && result.hero;
      const nextHero=renamed || (assistantAction && result.selected ? result.selected : action==="hero_add" ? params.name : refocus ? "" : hero);
      if (epoch===gameEpoch && root.isConnected) {
        const expanded=renamed || nextHero===hero ? [...root.querySelectorAll("details[data-gm-detail][open]")]
          .map(el=>el.dataset.gmDetail) : [];
        if(action==="home_move" && params.section.startsWith("r")) expanded.push("room:"+params.section);
        refreshHero=nextHero;
        await gameView(key,section,nextHero,expanded,assistantAction ? result.result : "",null,turn);
      }
    } catch(e) {
      if (epoch===gameEpoch && root.isConnected) {
        const lost=e.message==="stale" || !e.status || e.status===408 || e.status>=500;
        if (retry && !accepted && lost) {
          // The move already exists. Fetch its scene without resending the retry.
          followScene(h.name);
          toast(mini.read_failed,true);
          return;
        }
        const uncertain=!accepted && params.move_id && lost;
        if (uncertain) {
          // Read the receipt instead of replaying a possibly committed move.
          refreshHero=h.name;
          try {
            await gameView(key,section,h.name);
            if (receipts.get(h.name)?.id===params.move_id && !root.inert && S.party===key)
              toast(mini.gm_move_unknown,true);
            return;
          } catch (_) {
            if (epoch!==gameEpoch || !root.isConnected) return;
          }
        } else if (!accepted && turn && receipts.get(h.name)===turn) {
          receipts.delete(h.name);
        }
        if (accepted || uncertain) {
          body.inert=true;
          tabs.inert=true;
          const status=node(top,"span","muted",accepted ? mini.done+" · "+t[17] : mini.gm_move_unknown);
          status.setAttribute("role","status");
          refresh.disabled=false;
          refresh.focus();
          if (uncertain) followScene(h.name,turn);
          else if (accepted && (submitted || retry)) followScene(refreshHero,turn);
        }
        toast(uncertain ? mini.gm_move_unknown : (accepted ? t[17] : t[52])+" · "+e.message,true);
      }
    } finally {
      pending.forEach(control=>{if(control.isConnected) control.disabled=false;});
      busy=false;
      if (epoch===gameEpoch) root.removeAttribute("aria-busy");
    }
  }
  const header=node(root,"header","gm-hero");
  const weather=Object.hasOwn(mini.gm_weather,s.weather)?mini.gm_weather[s.weather]:s.weather;
  node(header,"small","eyebrow", [s.time,sim.date,weather].filter(Boolean).join(" · "));
  node(header,"h2","",s.title);
  node(header,"p","", [h.name,s.place?.name===s.title?null:s.place?.name,t[35]+" "+s.revision].filter(Boolean).join(" · "));
  if (s.combat && s.acting_hero) {
    node(header,"p","",s.combat_label || t[73]+" · "+s.acting_hero);
  }
  if (s.heroes?.length>1) {
    const cast=row(header);
    for (const member of s.heroes) {
      const btn=button(cast,member.name,()=>gameView(key,section,member.name));
      btn.disabled=member.name===h.name;
      btn.setAttribute("aria-pressed",String(btn.disabled));
    }
  }
  const tabs=node(root,"nav","gm-tabs");
  const body=node(root,"div","gm-body");
  const buttons=new Map();
  const usable=s.mode==="open" ? [10,11,"crew",12,13,14] : [10,11];
  if (!usable.includes(section)) section=10;
  for (const i of usable) buttons.set(i,button(tabs,i==="crew"?mini.gm_crew:t[i],()=>draw(i)));
  function entries(title,list,render) {
    if (!list?.length) return;
    const block=card(body,title);
    for(const entry of list) render(node(block,"div","gm-entry"),entry);
  }
  const text=(p,value)=>node(p,"p","",value);
  const send=(p,label,action,field,extra={})=>{
    const form=node(p,"form","gm-input");
    const input=node(form,"input","");
    input.setAttribute("aria-label",label);
    input.placeholder=label; input.maxLength=500; input.required=true;
    node(form,"button","btn",t[16]);
    form.onsubmit=e=>{e.preventDefault(); const value=input.value.trim(); if(!value) return;
      if(typeof action==="function") act(action(value));
      else act(action,{...extra,[field]:value});};
    return input;
  };
  function crew() {
    if (s.ended) return text(body,t[56]);
    const heroes=new Map(s.heroes.map(member=>[member.name,member.hp]));
    const foes=Object.entries(s.enemies || {}).filter(([,enemy])=>enemy.hp>0);
    const hp=new Map([...heroes,...foes.map(([name,enemy])=>[name,enemy.hp])]);
    const order=s.combat ? s.turn_order.slice() : [...hp.keys()].filter(name=>hp.get(name)>0);
    const excluded=new Set();
    const block=card(body,mini.gm_order);
    const seats=node(block,"div","gm-seats");
    const controls=row(block);
    function move(index,delta) {
      const [name]=order.splice(index,1);
      order.splice(index+delta,0,name);
      drawOrder();
      seats.children[index+delta].querySelector("input").focus();
    }
    function drawOrder() {
      seats.replaceChildren();
      for (const [index,name] of order.entries()) {
        const seat=node(seats,"div","gm-seat");
        const label=node(seat,"label","");
        if (!s.combat) {
          const check=node(label,"input","");
          check.type="checkbox";
          check.checked=!excluded.has(name);
          check.onchange=()=>{
            if (check.checked) excluded.delete(name); else excluded.add(name);
            updateStart();
          };
        } else if (s.whose_turn===name) {
          seat.setAttribute("aria-current","step");
          node(label,"strong","","▶");
        }
        const info=node(label,"span","");
        node(info,"strong","",name);
        node(info,"small","",(heroes.has(name)?mini.gm_member:mini.gm_enemy)+" · "+(hp.get(name) || 0)+" HP");
        if (s.combat) continue;
        for (const [delta,icon,title] of [[-1,"↑",mini.gm_up],[1,"↓",mini.gm_down]]) {
          const b=button(seat,icon,()=>move(index,delta));
          b.disabled=index+delta<0 || index+delta>=order.length;
          b.setAttribute("aria-label",title+" · "+name);
        }
      }
    }
    drawOrder();
    if (s.combat) {
      if(h.name!==s.acting_hero) {
        button(controls,t[73]+" · "+s.acting_hero,()=>gameView(key,"crew"));
      } else {
        button(controls,mini.gm_pass,()=>act("turn_pass"),"btn");
        button(controls,mini.gm_stop,()=>act("combat_stop"));
      }
      return;
    }
    const start=button(controls,mini.gm_start,()=>act("combat_start",{order:order.filter(n=>!excluded.has(n))}),"btn");
    function updateStart() {
      start.disabled=!order.some(n=>heroes.has(n) && !excluded.has(n));
    }
    updateStart();
    function addMember(action,title,fields) {
      const details=node(body,"details","gm-more gm-card");
      node(details,"summary","",title);
      const form=node(details,"form","gm-wizard");
      for (const [field,limit,min,value] of fields) {
        const label=node(form,"label","",mini["gm_"+field]);
        const input=node(label,field==="backstory"?"textarea":"input","");
        input.name=field;
        if (min!==undefined) {
          input.type="number"; input.min=min; input.max=limit; input.value=value;
          input.required=true;
        } else {
          input.required=field==="name"; input.maxLength=limit;
          if(field==="damage") input.placeholder="d6";
        }
      }
      node(form,"button","btn",title);
      form.onsubmit=event=>{
        event.preventDefault();
        const data={};
        for (const [key,value] of new FormData(form)) if (value.trim()) data[key]=value.trim();
        if (data.name) act(action,data);
      };
    }
    addMember("hero_add",mini.gm_add_hero,[["name",40],["role",80],["hp",30,4,10],["player",60],["strong",80],["weak",80],["backstory",1200]]);
    addMember("enemy_add",mini.gm_add_enemy,[["name",40],["hp",500,1,6],["defence",50,1,11],["damage",24]]);
  }
  function feed(book) {
    if(!book?.title) return;
    const box=masterEditor(body,book.title,"gm-feed");
    text(box,book.summary);
    function controlsFor(parent,items,title,limit) {
      const offers=items.filter(item=>!item.instant);
      for(const item of items.filter(item=>item.instant)) {
        button(row(parent),item.label,async()=>{
          if(await confirmAsk([h.name,item.detail].join("\n")) && box.isConnected)
            await act("social_move",{choice:item.command,caption:""});
        });
      }
      if(offers.length) {
        const field=node(parent,"input");
        field.setAttribute("aria-label",title);
        field.autocomplete="off";
        field.maxLength=limit;
        const hints=[...new Set(offers.map(item=>item.hint))];
        node(parent,"small","muted",hints.join("\n"));
        const actions=row(parent);
        const controls=offers.map(item=>button(actions,item.label,async()=>{
          const caption=field.value.trim();
          if(caption && await confirmAsk([h.name,item.label,caption].join("\n")) && box.isConnected)
            await act("social_move",{choice:item.command,caption});
        }));
        field.oninput=()=>controls.forEach(b=>{b.disabled=!field.value.trim();});
        field.oninput();
      }
    }
    const rivalKeys=new Set(["rival","challenge","collab","leave_race"]);
    const main=[],race=[];
    for(const [key,item] of Object.entries(book.offers)) {
      (rivalKeys.has(key)?race:main).push(item);
    }
    controlsFor(box,main,book.title,80);
    if(race.length) {
      const group=node(box,"details","gm-rivalry");
      node(group,"summary","",book.rivalry);
      controlsFor(group,race,book.rivalry,40);
    }
    if(book.articles?.length) {
      const archive=node(box,"details","gm-press");
      node(archive,"summary","",book.press);
      for(const article of book.articles) text(archive,article);
    }
    for(const item of book.feed) text(box,item);
  }
  function broadcasts(book) {
    if(!book?.title) return;
    const box=masterEditor(body,book.title,"gm-broadcast");
    text(box,book.summary);
    const live=row(box);
    let shop;
    for(const [key,offer] of Object.entries(book.offers)) {
      const gear=book.slots.includes(key);
      if(gear && !shop) shop=masterEditor(box,book.gear,"gm-equipment");
      const line=gear ? node(shop,"div","gm-slot") : live;
      const submit=button(line,offer.label,async()=>{
        if(await confirmAsk([h.name,offer.detail].join("\n")) && box.isConnected)
          await act("broadcast_move",{choice:offer.command});
      });
      submit.disabled=!offer.ready;
      if(gear) node(line,"small","muted",offer.help);
    }
    if(book.history.length) {
      const log=node(box,"details");
      node(log,"summary","",book.log);
      for(const item of book.history) text(log,item);
    }
  }
  function decisions(book) {
    if(!book?.title) return;
    const box=masterEditor(body,book.title,"gm-decisions");
    for(const item of [...book.open,...book.closed]) {
      const entry=node(box,"div","gm-decision");
      node(entry,"strong","",item.title);
      text(entry,item.prompt || item.outcome);
      if(!item.command) continue;
      const choice=item.command;
      if(item.prompt) {
        const field=node(entry,"input");
        field.setAttribute("aria-label",item.title);
        field.autocomplete="off";
        field.maxLength=120;
        node(entry,"small","muted",book.hint);
        const save=button(entry,book.record,async()=>{
          const outcome=field.value.trim();
          if(outcome && await confirmAsk([h.name,item.title,outcome].join("\n")) && entry.isConnected)
            await act("crisis_move",{choice,outcome});
        });
        save.disabled=true;
        field.oninput=()=>{save.disabled=!field.value.trim();};
      } else {
        button(entry,book.again,async()=>{
          if(await confirmAsk([h.name,item.title,book.again+"?"].join("\n")) && entry.isConnected)
            await act("crisis_move",{choice});
        });
      }
    }
    if(book.history.length) {
      const log=node(box,"details");
      node(log,"summary","",book.journal);
      for(const item of book.history) text(log,item.title+" · "+item.outcome);
    }
  }
  function residence(book) {
    if(!book?.groups?.length) return;
    const block=masterEditor(body,book.title,"gm-home");
    text(block,book.summary);
    const form=node(block,"div","gm-setup");
    const select=control(form,book.selector,"select");
    for(const section of book.groups) node(select,"option","",section.title).value=section.key;
    const activeRoom=book.groups.find(section=>opened.includes("room:"+section.key));
    if(activeRoom) select.value=activeRoom.key;
    const offers=node(block,"div","gm-homes");
    function show() {
      offers.replaceChildren();
      const group=book.groups[select.selectedIndex];
      for(const op of group.items) {
        const entry=node(offers,"div","gm-house");
        node(entry,"strong","",op.title);
        if(op.detail) node(entry,"div","muted",op.detail);
        if(op.enabled && op.key==="hide") {
          const field=node(entry,"input","gm-hide-note");
          field.setAttribute("aria-label",op.title);
          field.maxLength=120;
          field.autocomplete="off";
          const submit=button(entry,op.label,()=>act("home_move",{section:group.key,choice:op.key,note:field.value.trim()}));
          submit.disabled=true;
          field.oninput=()=>{submit.disabled=!field.value.trim();};
        } else if(op.enabled) button(entry,op.label,async()=>{
          if((group.key.startsWith("d") || op.key==="leave" || op.key==="search") &&
            !await confirmAsk([h.name,group.title,op.title,op.detail].join("\n"))) return;
          await act("home_move",{section:group.key,choice:op.key});
        });
      }
    }
    select.onchange=show;
    show();
  }
  function wallet(book) {
    if(!book?.title) return;
    const block=masterEditor(body,book.title,"gm-bank");
    text(block,book.summary);
    if(book.terms) text(block,book.terms);
    if(book.operations.length) {
      const form=node(block,"form","gm-setup");
      const select=control(form,mini.move_fields.action,"select");
      for(const op of book.operations) node(select,"option","",op.label).value=op.key;
      const amount=control(form,mini.move_fields.amount);
      amount.type="number";
      amount.inputMode="numeric";
      amount.min=1;
      amount.required=true;
      const submit=node(form,"button","btn");
      select.onchange=()=>{
        const op=book.operations[select.selectedIndex];
        amount.value="";
        amount.max=op.max;
        amount.placeholder=op.hint;
        submit.textContent=op.label;
      };
      select.onchange();
      form.onsubmit=async e=>{
        e.preventDefault();
        const op=book.operations[select.selectedIndex], value=amount.valueAsNumber;
        if(op.key==="bank_loan" && !await confirmAsk([h.name,op.label+" · "+value,book.terms].join("\n"))) return;
        await act("bank_move",{operation:op.key,amount:value});
      };
    }
    if(book.statement.length) {
      node(block,"strong","",book.history);
      for(const entry of book.statement) text(block,entry);
    }
  }
  function movePicker() {
    const managed=["handoff","social","broadcast","crisis","education","hire","shift","quit","promote","deposit","withdraw","repay","bank_loan","purse_in","purse_out","bank_to_purse","purse_to_bank","rent","leavehome","stash","take","hidehome","searchhome"];
    const words=(sim.pledges || []).filter(r=>sim.open_words?.includes(r.id));
    const available=(s.people?.npcs || []).filter(n=>n.available && !n.name.includes("|"));
    const nearby=available.filter(n=>n.near);
    const absent=Object.keys(sim.absent || {}).filter(name=>!name.includes("|"));
    if(!available.length && !absent.length && sim.company==null) managed.push("company");
    if(!words.length) managed.push("keep_word","break_word");
    if(!nearby.length) managed.push("npc_pledge");
    const cast=(s.people?.npcs || []).map(n=>n.name).filter(name=>!name.includes("|"));
    const facts=Object.entries(sim.knowledge || {}).filter(([who])=>!who.includes("|")).flatMap(([who,rows])=>{
      const options=rows.map((r,i)=>[who+"|"+(i+1),who+" · "+r["факт"]+" · "+r["уверенность"]+"/3"]);
      if(rows.length>1) options.push([who+"|all",mini.knowledge.forget_all+" · "+who+" ("+rows.length+")"]);
      return options;
    });
    const connections=Object.entries(sim.ties || {}).flatMap(([a,edges])=>
      edges.map(r=>[a+"|"+r["с кем"],a+" → "+r["с кем"]]));
    const reports=(sim.rumors || []).filter(r=>!r.denied && !r.hushed && !r.stale && !r.circle);
    if(!reports.length) managed.push("deny","hush");
    if(!nearby.length) managed.push("rumor_local");
    if(!cast.length) managed.push("npc_learn");
    if(s.edit?.contacts || cast.length<2) managed.push("npc_link");
    if(!facts.length) managed.push("npc_forget");
    if(s.edit?.contacts || !connections.length) managed.push("npc_unlink");
    const verbs=allowed.filter(key=>!managed.includes(key));
    if(!verbs.length) return;
    const fields=mini.move_fields;
    const block=masterEditor(body,t[54],"gm-moves");
    const form=node(block,"form","gm-setup");
    const select=control(form,fields.action,"select");
    node(select,"option","","—").value="";
    select.required=true;
    for(const verb of verbs) node(select,"option","",mini.moves[verb]).value=verb;
    const params=node(form,"div","gm-args");
    const submit=node(form,"button","btn",fields.action);
    const fixed="look work heal eat drink wash jobhunt buy death_save serve hospital counter retreat".split(" ");
    const schema={
      wait:"time",rest:"time",date:"time",deadline:"minutes body",event:"time body more?",
      train:"minutes",admit:"days",encounter:"target health armor damage",borrow:"amount target?",
      message:"target body",
      pledge:"word_minutes target? body",npc_pledge:"word_minutes target body",
      promise:"target body",favor:"target body",fulfill:"target body",meet:"target body?",
      lesson:"target language",birthday:"target time",finish:"body",
      cast:"spell more?",forget:"spell",learn:"spell more?",aid:"target",craft:"item",
      fight:"details?",steal:"details?",shop:"details?",attack:"details?"
    };
    function witnessFields(verb) {
      const labels=mini.knowledge;
      const names=cast.map(name=>[name,name]);
      function pick(key,items,initial="") {
        const field=control(params,labels[key],"select");
        field.required=key!=="tone";
        node(field,"option","",field.required?"—":labels.default).value="";
        for(const [value,description] of items) node(field,"option","",description).value=value;
        field.value=initial;
        return field;
      }
      if(verb==="visit") {
        const v=mini.visits, guests=sim.visits || [];
        for(const guest of guests) {
          text(params,[guest.name,guest.reason,guest.place,guest.remaining+" "+v.left].join(" · "));
        }
        const actions=["open"];
        if(guests.length) actions.push("end");
        if(guests.length>1) actions.push("clear");
        const op=pick("visit_action",actions.map(k=>[k,v[k]]),"open");
        op.onchange=()=>{
          while(params.lastElementChild!==op.parentElement) params.lastElementChild.remove();
          submit.textContent=v[op.value] || mini.moves.visit;
          if(op.value==="open"){
            const name=control(params,v.guest);
            name.maxLength=80;
            name.required=true;
            name.pattern="[^|]+";
            const reason=control(params,v.reason);
            reason.maxLength=80;
            reason.pattern="[^|]*";
            const duration=control(params,v.minutes);
            duration.type="number";
            duration.min="15";
            duration.max="480";
            duration.value="90";
            duration.required=true;
          }
          if(op.value==="end") pick("participant",guests.map(g=>[g.name,g.name]),guests[0].name);
        };
        op.onchange();
        return;
      }
      if(verb==="company") {
        submit.textContent=labels.apply;
        const current=sim.company;
        const here=nearby.map(n=>n.name);
        if(current===null) text(params,labels.automatic);
        text(params,here.join(", ") || labels.company.none);
        const all=available.map(n=>n.name);
        for(const name of absent) text(params,name+" · "+labels.company[sim.absent[name].status]);
        const choices={only:all,remove:here,add:all.filter(n=>!here.includes(n)),gone:all,far:all,back:absent};
        const op=pick("change",Object.entries(labels.company).filter(([key])=>{
          if(key==="clear") return absent.length>0;
          if(key==="auto") return current!=null;
          if(key==="none") return current==null || here.length>0;
          if(key==="add" && (current==null || here.length>=6)) return false;
          if(key==="remove" && current==null) return false;
          return choices[key].length>0;
        }));
        op.onchange=()=>{
          while(params.lastElementChild!==op.parentElement) params.lastElementChild.remove();
          if(choices[op.value]) pick("participant",choices[op.value].map(name=>[name,name]));
        };
        return;
      }
      if(verb==="rumor_circle" || verb==="standing") {
        const options=Object.entries(labels.circles).map(([key,title])=>[key,title+" · "+(sim.standing?.[key] ?? 0)]);
        const circle=pick("circle",options);
        const field=control(params,verb==="standing"?labels.score:labels.fact);
        field.required=true;
        if(verb==="standing") {
          field.maxLength=6;
          field.pattern="[+\\-]?[0-9]{1,5}";
          field.placeholder="+5";
        } else {
          field.minLength=6;
          field.maxLength=200;
          field.pattern="[^|]+";
        }
        const log=node(params,"div","gm-circle-log");
        circle.onchange=()=>{
          log.replaceChildren();
          for(const entry of [...(sim.circles || [])].reverse()) {
            if(entry.circle===circle.value) text(log,entry.text);
          }
        };
        return;
      }
      if(verb==="deny" || verb==="hush") {
        const report=pick("report",reports.map(r=>[r.id,"#"+r.id+" · "+r.text]));
        const detail=node(params,"p","gm-report-text");
        detail.hidden=true;
        report.onchange=()=>{
          detail.textContent=reports.find(r=>String(r.id)===report.value)?.text || "";
          const label=report.selectedOptions[0]?.textContent || "";
          const measure=document.createElement("canvas").getContext("2d");
          measure.font=getComputedStyle(report).font;
          detail.hidden=!report.value || measure.measureText(label).width<=report.clientWidth-48;
        };
        if(verb==="hush") {
          const amount=control(params,[labels.payment,h.name,s.edit?.currency].filter(Boolean).join(" · "));
          amount.disabled=Boolean(s.edit?.barter_label);
          amount.inputMode="numeric";
          amount.maxLength=9;
          amount.pattern="[0-9]{1,9}";
          amount.placeholder="0";
          amount.required=false;
        }
        return;
      }
      if(verb==="seed") {
        const claim=control(params,labels.fact);
        claim.required=true;
        claim.pattern="[^|]+";
        claim.minLength=6;
        claim.maxLength=200;
        return;
      }
      if(verb==="rumor" || verb==="rumor_local") {
        const subjects=new Set([h.name,...(s.heroes || []).map(member=>member.name),...cast]);
        pick("subject",[...subjects].filter(n=>n && !n.includes("|")).map(n=>[n,n]),h.name);
        const claim=control(params,labels.fact);
        claim.required=true;
        claim.pattern="[^|]+";
        claim.maxLength=160;
        return;
      }
      if(verb==="npc_forget") return pick("fact",facts);
      if(verb==="npc_unlink") return pick("relation",connections);
      if(verb==="npc_link") {
        const left=pick("left",names);
        const right=pick("right",names);
        left.onchange=()=>{
          if(left.value===right.value) right.value="";
          for(const opt of right.options) opt.disabled=!!opt.value && opt.value===left.value;
        };
        pick("relation",Object.entries(labels.roles));
        pick("tone",[["-2",labels.cold],["0",labels.neutral],["2",labels.warm]]);
        return;
      }
      pick("who",names);
      const source=control(params,labels.source);
      source.maxLength=40;
      source.pattern="[^|]+";
      pick("confidence",[["1","1"],["2","2"],["3","3"]],"3");
      const fact=control(params,labels.fact);
      fact.required=true;
      fact.pattern="[^|]+";
      fact.maxLength=120;
    }
    select.onchange=()=>{
      const verb=select.value;
      submit.disabled=!verb;
      submit.textContent=mini.moves[verb] || fields.action;
      params.replaceChildren();
      if(!verb || fixed.includes(verb)) return;
      if(verb==="court" && s.justice) {
        const card=s.justice;
        for (const line of card.summary.split("\n")) node(params,"p","",line);
        const selectCase=control(params,mini.moves.court,"select");
        selectCase.required=true;
        node(selectCase,"option","","—").value="";
        for(const [id,offer] of Object.entries(card.choices))
          node(selectCase,"option","",offer.label).value=id;
        const detail=node(params,"p","");
        const amount=node(params,"div","");
        selectCase.onchange=()=>{
          const offer=card.choices[selectCase.value];
          detail.textContent=offer?.detail || "";
          amount.replaceChildren();
          if(selectCase.value==="bribe") {
            const input=control(amount,card.amount,"input");
            Object.assign(input,{type:"number",min:"1",max:String(card.balance),required:true});
          }
        };
        submit.textContent=card.confirm;
        return;
      }
      if(["visit","npc_learn","npc_forget","npc_link","npc_unlink","rumor","rumor_local","deny","seed","hush","rumor_circle","standing","company"].includes(verb)) return witnessFields(verb);
      if(verb==="keep_word" || verb==="break_word") {
        const choice=control(params,fields.word,"select");
        choice.required=true;
        node(choice,"option","","—").value="";
        for(const r of words) {
          const label=[r["кто"],r["кому"]].filter(Boolean).join(" → ")+" · "+r["что"];
          node(choice,"option","",label).value=r.id;
        }
        return;
      }
      const keys=(schema[verb] || "details").split(" ");
      for(const k of keys) {
        const name=k.replace("?","");
        if(verb==="npc_pledge" && name==="target") {
          const speaker=control(params,fields.speaker,"select");
          speaker.required=true;
          node(speaker,"option","","—").value="";
          for(const n of nearby) node(speaker,"option","",n.name).value=n.name;
          continue;
        }
        const value=control(params,fields[name]);
        if(name==="word_minutes") {
          value.type="number";
          value.min=0;
          value.max=525600;
          value.value="0";
        }
        if(verb==="pledge" || verb==="npc_pledge") {
          if(name==="target") value.maxLength=80;
          if(name==="body") value.maxLength=100;
        }
        value.required=!k.endsWith("?");
        if(keys.length>1 && name!=="more") value.pattern="[^|]+";
        if(verb==="date") value.type="date";
        if(["amount","days","minutes","health","armor"].includes(name)) {
          value.type="number";
          value.min=name==="armor"?0:1;
        }
        if(name==="time" && ["wait","rest"].includes(verb)) value.placeholder="30m · 8 · 23:00";
        if(name==="damage") value.placeholder="1d6";
      }
    };
    select.onchange();
    form.onsubmit=async e=>{
      e.preventDefault();
      const verb=select.value;
      const args=[...params.querySelectorAll("input,select")].map(input=>input.value.trim());
      while(args.length && !args.at(-1)) args.pop();
      if(verb==="court") {
        const offer=s.justice.choices[args[0]];
        if(!offer || !await confirmAsk(offer.label+"\n"+offer.detail+
          (args[1]?"\n"+s.justice.amount+" · "+args[1]:""))) return;
      }
      if(verb==="visit" && args[0]==="clear" && !await confirmAsk(mini.visits.confirm)) return;
      if(verb==="hush" && !await confirmAsk([
        mini.knowledge.confirm_hush,params.querySelector("select").selectedOptions[0].textContent,
        h.name+" · −"+(args[1] || "0")+" "+(s.edit?.currency || "")
      ].join("\n"))) return;
      if(verb==="deny" && !await confirmAsk(mini.knowledge.confirm_deny+"\n"+
          params.querySelector("select").selectedOptions[0].textContent)) return;
      if(["npc_forget","npc_unlink"].includes(verb) &&
          !await confirmAsk(mini.knowledge.remove+"\n"+params.querySelector("select").selectedOptions[0].textContent)) return;
      if(verb==="finish" && !await confirmAsk(mini.gm_story_confirm)) return;
      await act([verb,args.join("|")].join(" ").trim());
    };
  }
  function assistant(book) {
    if(!book?.stamp) return;
    if(book.guide) {
      const guide=masterEditor(body,book.guide.title+" · "+h.name,"gm-guide");
      const list=node(guide,"dl","gm-guide-lines");
      for(const line of book.guide.lines) {
        const split=line.indexOf(" · ");
        const row=node(list,"div","");
        if(split>0) node(row,"dt","",line.slice(0,split).replace(/^• /,""));
        node(row,"dd","",split>0?line.slice(split+3):line);
      }
    }
    const box=masterEditor(body,book.btn_ask+" · "+h.name,"gm-assistant");
    box.open=box.open || !!book.pending || !!reply;
    if(reply) {
      const answer=node(box,"div","gm-answer",reply);
      answer.setAttribute("role","status");
      answer.tabIndex=-1;
      requestAnimationFrame(()=>{ if(answer.isConnected) answer.focus(); });
    }
    const run=(action,params)=>act(action,{...params,stamp:book.stamp,hero:h.name});
    if(book.pending) {
      const review=node(box,"section","gm-card gm-review");
      node(review,"strong","",book.pending.summary.split("\n")[0]);
      node(review,"div","gm-answer",book.pending.summary.split("\n").slice(1).join("\n"));
      const controls=row(review);
      const token=book.pending.token;
      button(controls,book.table_apply,()=>run("table_accept",{token}),"btn");
      button(controls,book.table_discard,()=>run("table_cancel",{token}));
    }
    const form=node(box,"form","gm-setup");
    const choices=node(form,"div","gm-row");
    const hint=node(form,"label");
    const caption=node(hint,"span");
    const field=node(hint,"textarea");
    field.required=true;
    field.rows=3;
    field.maxLength=1200;
    const submit=node(form,"button","btn");
    submit.type="submit";
    let action;
    const modes=[];
    function select(kind) {
      action=kind;
      const question=kind==="table_ask";
      caption.textContent=question?book.ask_scene:book.table_scene;
      submit.textContent=question?book.btn_ask:book.btn_table;
      for(const [id,button] of modes) button.setAttribute("aria-pressed",String(kind===id));
    }
    if(!book.pending) {
      for(const [kind,label] of [["table_ask",book.btn_ask],["table_propose",book.btn_table]])
        modes.push([kind,button(choices,label,()=>select(kind))]);
    }
    select("table_ask");
    form.onsubmit=async event=>{
      event.preventDefault();
      if(field.value.trim() && box.isConnected) await run(action,{text:field.value.trim()});
    };
  }
  function canonNotice(parent) {
    const box=node(parent,"div","gm-canon-warning");
    box.setAttribute("role","status");
    const active=()=>epoch===gameEpoch && box.isConnected;
    function update(state,remaining) {
      if (!active()) return;
      if (state.canon_warning) {
        text(box,state.canon_warning.message);
        button(box,state.canon_warning.rewrite,()=>act("rewrite_scene"));
      } else if (state.checking_canon && remaining>0) {
        setTimeout(async()=>{
          if (!active() || busy) return;
          try {
            const next=await api("game",{party:key,hero});
            if (next.revision===s.revision && next.narration===s.narration)
              update(next,remaining-1);
          } catch { /* Reopening the scene also loads any saved notice. */ }
        },1500);
      } else box.remove();
    }
    update(s,30);
  }
  function scene() {
    const shortcuts=[["look",40,{}],["wait",38,{minutes:60}],["sleep",39,{hours:8}],["shop",41,{}],["jobhunt",42,{}]];
    if (s.recap?.length) {
      const recap=card(body,s.recap[0]);
      recap.classList.add("gm-recap");
      for(const line of s.recap.slice(1)) text(recap,line);
    }
    const c=card(body);
    if (s.mode==="open") {
      if(!s.freeplay && !s.ended) node(c,"strong","gm-story-line",s.story_line);
      const last=s.history?.at(-1);
      if (last) {
        const shortcut=shortcuts.find(([verb])=>verb===last.action);
        const label=shortcut ? t[shortcut[1]] : Object.hasOwn(mini.moves,last.action) && mini.moves[last.action];
        node(c,"small","eyebrow",last.caption || label || last.action);
      }
      if (s.narration) {
        const [story,...notes]=s.narration.split("\n");
        text(c,story);
        for(const note of notes) if(note.trim()) node(c,"p","gm-scene-note",note);
      } else text(c,last ? s.last : s.premise);
      if (s.canon_warning || s.checking_canon) canonNotice(c);
      if (s.scene_retry) button(c,s.scene_retry,()=>act("retry_narration"));
    } else for(const line of s.dialogue || []) text(c,line);
    if (s.ended) { if(!s.last?.includes(s.ended) || s.narration) text(c,s.ended); text(c,t[56]); return; }
    if (s.combat && !allowed.length && s.acting_hero && h.name!==s.acting_hero) {
      button(c,t[73]+" · "+s.acting_hero,()=>gameView(key,10));
      return;
    }
    const offer=s.theme_offer;
    if (offer) {
      const topic=card(body,offer.question);
      text(topic,offer.about);
      const controls=row(topic);
      button(controls,offer.yes,()=>act("theme_offer",{value:offer.key,yes:1}),"btn");
      button(controls,offer.no,()=>act("theme_offer",{value:offer.key,yes:0}));
    }
    if (s.narration && s.choices?.length && allowed.length) {
      node(c,"small","eyebrow",mini.gm_options);
      const options=node(c,"div","gm-options");
      for (const choice of s.choices) button(options,choice,()=>act("choice",{text:choice}));
    }
    const moves=row(c);
    if (s.mode!=="open") {
      for(const verb of allowed) button(moves,mini.moves[verb],()=>act(verb));
      return;
    }
    for(const [verb,i,payload] of shortcuts) {
      if (verb==="shop" && s.nearby_stores) continue;
      if (allowed.includes(verb==="sleep"?"rest":verb)) button(moves,t[i],()=>act(verb,payload));
    }
    if(allowed.includes("education")) button(moves,mini.moves.education,()=>act("education"));
    for (const m of [...(s.fight||[]),...(s.quick_moves||[])]) {
      if (m.text.startsWith("court ")) continue;
      if (m.text==="hospital" && s.clinic?.actions?.length) continue;
      button(moves,m.label,()=>act(m.text));
    }
    assistant(s.assistant);
    const move=send(body,t[15],"say","text");
    move.dataset.gmMove="";
    move.value=drafts.get(h.name) || "";
    move.oninput=()=>{
      if (move.value) drafts.set(h.name,move.value);
      else drafts.delete(h.name);
    };
    const narrating=s.play_mode==="narrated";
    button(body,narrating ? mini.gm_btn_disable_narration : mini.gm_btn_enable_narration,async()=>{
      if(narrating || await confirmAsk(mini.gm_narration_consent))
        await act("narration",{enabled:!narrating});
    });
    decisions(s.dilemmas);
    feed(s.social);
    broadcasts(s.broadcast);
    wallet(s.banking);
    residence(s.residence);
    movePicker();
    entries(t[41],s.nearby_stores,(p,store)=>{
      const label=[store.shop, store.hours, store.open ? "" : t[74]].filter(Boolean).join(" · ");
      button(p,label,()=>act("shop "+store.shop)).disabled=!store.open;
    });
    const clinic=s.clinic;
    if (clinic && (clinic.status || clinic.actions.length || clinic.hosp.length)) {
      const block=card(body,clinic.title);
      if(clinic.status) text(block,[clinic.status,clinic.remaining].filter(Boolean).join(" · "));
      if(clinic.wait) button(block,clinic.wait.label,()=>act("clinic_wait",{quote:clinic.wait.quote}));
      for(const offer of [...clinic.actions,...clinic.hosp]) {
        button(block,offer.label,async()=>{
          if(offer.debt && !await confirmAsk(h.name+" · "+clinic.title+"\n"+offer.label)) return;
          await act("clinic",{what:offer.key,quote:offer.quote});
        });
      }
    }
    const shop=s.shop_card, choice=s.choice_card;
    if(shop?.open) {
      const heading=[shop.shop,shop.funds_label,shop.money].filter(Boolean).join(" · ");
      if(!shop.goods.length && shop.empty_label) text(card(body,heading),shop.empty_label);
      entries(heading,shop.goods,(p,g)=>{
        const name=shop.item_labels?.[g.item] || g.item;
        const buy=button(p,t[43]+" · "+name+"  "+g.price,()=>act("shop_buy",{shop:shop.shop,item:g.item}));
        buy.disabled=Number(g.price)>Number(shop.money);
      });
    }
    if(choice?.kind==="education") {
      entries(choice["вопрос"],choice["варианты"],(p,v)=>{
        node(p,"strong","",v.title);
        if(v.detail) text(p,v.detail);
        if(v.available) {
          const index=choice["варианты"].indexOf(v);
          const b=button(p,v.button,()=>act("choice_card",{tag:choice.tag,index}));
          b.setAttribute("aria-label",v.button+" · "+v.title);
        }
      });
    } else if(choice?.kind==="jobs") {
      const options=choice["варианты"];
      entries(choice["вопрос"],options.filter(v=>v.kind!=="quit_job" && v.kind!=="promote"),(p,v)=>{
        p.classList.add("gm-contract");
        const index=options.indexOf(v);
        const income=v.kind==="scheduled_income";
        node(p,"strong","",income?v.label:v.title);
        if(!income) text(p,v.detail);
        const add=(item,i)=>{
          const b=button(p,item.button,()=>act("choice_card",{tag:choice.tag,index:i}));
          b.disabled=!item.available;
          b.setAttribute("aria-label",item.label);
        };
        if(!income) add(v,index);
        const quit=options[index+1];
        if(v.kind==="shift_job" && quit?.kind==="quit_job" && quit.title===v.title) add(quit,index+1);
        if(v.kind==="shift_job") {
          const promotion=options.find(item=>item.kind==="promote" && item.title===v.title);
          if(promotion) {
            text(p,"↑ "+promotion.detail);
            add(promotion,options.indexOf(promotion));
          }
        }
      });
    } else if(choice) entries(choice["вопрос"],choice["варианты"],(p,v)=>button(p,v.label,()=>act("choice_card",{tag:choice.tag,index:choice["варианты"].indexOf(v)})).disabled=v.available===false);
    if(choice?.kind!=="education") entries("📚 "+mini.moves.education,s.education_alerts||[],(p,event)=>text(p,event));
    if(choice?.kind!=="jobs") entries("💼",s.work_alerts||[],(p,event)=>text(p,event));
    const calendar=sim.datebook;
    if(calendar) {
      for(const [title,items] of [[calendar.title,calendar.week],[calendar.later_title,calendar.later],[calendar.distant_title,calendar.distant]]) {
        if(!items.length) continue;
        const box=node(body,"details","gm-card gm-more gm-calendar");
        box.open=items===calendar.week && items.length<=4;
        node(box,"summary","",`📅 ${title} · ${items.length}`);
        for(const event of items) text(node(box,"div","gm-entry"),event);
      }
    } else entries("📅",sim.agenda,(p,event)=>text(p,event));
    entries(t[44],sim.deadlines,(p,d)=>text(p,d["что"]+" · "+(d["до"]-sim.minutes)+" min"));
  }
  function album() {
    const a=s.album;
    if (!a) return;
    const block=card(body,a.title);
    if (a.busy) {
      const refresh=async()=>{
        if (epoch!==gameEpoch || !block.isConnected || busy) return;
        try {
          const latest=await api("game",{party:key,hero});
          if (epoch!==gameEpoch || !block.isConnected || busy || latest.revision!==s.revision) return;
          if (latest.album?.busy) { setTimeout(refresh,3000); return; }
          s.album=latest.album;
          if (!s.album) { block.remove(); return; }
          const next=album();
          block.replaceWith(next);
        } catch(e) { toast(t[52]+" · "+e.message,true); }
      };
      setTimeout(refresh,1500);
    }
    const controls=row(block);
    button(controls,a.title+" · "+a.mode,()=>act("keyart"));
    if (a.queue && !a.busy) button(controls,a.draw+" ("+a.queue+")",()=>act("keyart_draw"));
    button(controls,a.portrait_label,()=>act("portrait")).disabled=a.busy;
    button(controls,a.scene_label,()=>act("scene_frame")).disabled=a.busy;
    button(controls,a.refresh,()=>gameView(key,section,hero));
    if (a.status) text(block,a.status);
    const preview=node(block,"div","gm-frame");
    let selected="";
    const list=row(block);
    for (const frame of a.frames) {
      button(list,"#"+frame.turn+" · "+frame.label,async()=>{
        selected=frame.id;
        const name=decodeURIComponent(frame.url.slice(5));
        const picture=await api("picture",{name,size:960});
        if (epoch!==gameEpoch || !preview.isConnected || selected!==frame.id) return;
        preview.replaceChildren();
        const image=node(preview,"img","");
        image.alt=frame.label;
        image.src=picture.src;
        image.style.maxWidth="100%";
      });
    }
    return block;
  }
  function heroDiary() {
    const diary=s.diary;
    if (!diary) return;
    const l=diary.labels;
    const block=editor(body,l.title,"gm-diary");
    const readonly=s.ended || s.combat;
    if (!diary.enabled) {
      if (!readonly) button(block,l.start,()=>act("edit",{op:"diary_start"}));
      else block.remove();
      return;
    }
    node(block,"h4","",l.compare);
    for (const line of diary.comparison.length ? diary.comparison : [l.empty])
      text(block,line);
    if (!readonly) {
      const form=formFor(block,()=>({op:"diary_write",value:note.value.trim()}));
      const note=control(form,l.write);
      note.required=true;
      note.maxLength=200;
      node(form,"button","btn",mini.gm_save);
    }
    for (const line of diary.entries) text(block,line);
    if (!readonly) button(block,l.clear,async()=>{
      if (await confirmAsk(l.confirm) && block.isConnected)
        await act("edit",{op:"diary_clear",confirm:true});
    });
  }
  function recovery() {
    const review=s.edit?.history_analysis;
    if (!review) return;
    const l=review.labels;
    const scales=Object.entries(h.scales||{});
    if (scales.length) {
      const meters=card(body,l.scales);
      for(const [name,n] of scales) text(meters,name+" · "+n);
    }
    entries(l.habits,s.edit.habits,(p,x)=>{
      text(p,(x.when_label || x.when)+" · "+x.what);
      if (x.canon) node(p,"small","muted gm-source",x.canon);
      if (s.ended || s.combat) return;
      const actions=row(p);
      button(actions,x.on?l.disable:l.enable,()=>act("edit",{op:"habit",index:x.index}));
      if (l.remove) button(actions,l.remove,async()=>{
        if (await confirmAsk(l.remove+" · "+x.what+"?") && p.isConnected)
          await act("edit",{op:"habit",index:x.index,delete:1});
      });
    });
    if (!s.ended && !s.combat && s.edit.habit_triggers?.length) {
      const add=editor(body,l.add,"gm-add-habit");
      const form=formFor(add,()=>{
        const value=what.value.trim();
        if (value) return {op:"habit",add:1,when:when.value,what:value};
      });
      const when=control(form,l.when,"select");
      for (const trigger of s.edit.habit_triggers)
        node(when,"option","",trigger.label).value=trigger.value;
      const what=control(form,l.what);
      what.required=true;
      what.maxLength=240;
      node(form,"button","btn",mini.gm_save);
    }
    const learning=s.edit.habit_learning;
    if (learning) {
      const block=editor(body,learning.title,"gm-habit-learning");
      text(block,learning.help);
      for (const line of learning.rows) text(block,line);
      if (!s.ended && !s.combat && learning.rows.length)
        button(block,learning.reset,async()=>{
          if (await confirmAsk(learning.confirm+"?") && block.isConnected)
            await act("edit",{op:"habit_reset"});
        });
    }
    const presets=s.edit.habit_templates;
    if (!s.ended && !s.combat && presets?.length) {
      const block=editor(body,l.templates,"gm-habit-presets");
      const form=formFor(block,()=>({op:"habit_template",template:pick.value}));
      const pick=control(form,l.templates,"select");
      for(const option of presets)
        node(pick,"option","",option.when+" · "+option.what).value=option.key;
      const line=row(form);
      node(line,"button","btn",mini.gm_save);
      if (presets.length<=s.edit.habit_slots) {
        button(line,l.all+" ("+presets.length+")",async()=>{
          if (await confirmAsk(l.all+" ("+presets.length+")?") && block.isConnected)
            await act("edit",{op:"habit_template",template:"all"});
        });
      }
    }
    const box=node(body,"details","gm-card gm-more gm-review");
    node(box,"summary","",l.title);
    text(box,l.help);
    for (const step of review.steps) {
      const line=row(box);
      node(line,"span","",step.title+" · "+step.what);
      if(step.key==="family") {
        for(const item of review.family_candidates||[]) {
          text(line,(item.safe?"":l.uncertain+" · ")+item.text);
        }
      }
      if (step.need && !s.ended) {
        const apply=button(line,l.apply,()=>act("history_sync",{step:step.key}));
        apply.setAttribute("aria-label",l.apply+" · "+step.title);
      }
    }
    for (const report of review.reports) {
      const block=node(box,"div","gm-entry");
      node(block,"strong","",report.hero);
      for(const [key,n] of Object.entries(report.recoverable_scales)) text(block,key+" · "+n);
      for(const x of report.habit_candidates) {
        text(block,x.safe?x.text:l.uncertain);
        node(block,"small","muted",x.evidence);
      }
    }
    if (review.pending && !s.ended) button(box,l.sync,()=>act("history_sync"),"btn");
  }
  function masterEditor(parent, title, key) {
    const box=editor(parent,title,key);
    box.dataset.gmDetail=key;
    box.open=opened.includes(key);
    return box;
  }
  function masterChoice(parent, css, label, options, current, save) {
    const form=node(parent,"form","gm-setup "+css);
    const select=control(form,label,"select");
    select.required=true;
    if (!options.some(o=>o.key===current)) {
      const empty=node(select,"option","","—");
      empty.value="";
      empty.disabled=true;
      empty.selected=true;
    }
    for(const choice of options) {
      const item=node(select,"option","",choice.label);
      item.value=choice.key;
      item.selected=choice.key===current;
    }
    const submit=node(form,"button","gm-btn",mini.gm_save);
    submit.setAttribute("aria-label",mini.gm_save+" · "+label);
    form.onsubmit=e=>{
      e.preventDefault();
      if(select.value) save(select.value);
    };
    return {form,select,submit};
  }
  function ancestry() {
    const edit=s.edit, l=edit?.master_labels, info=edit?.race_info;
    if(!l || !info) return;
    const box=masterEditor(body,l.race+" · "+info.lines.join(" · "),"gm-ancestry");
    const frozen=s.ended||s.combat;
    const change=(op,value)=>act("edit",{op,value});
    if(info.tf.length) {
      text(box,info.tf[0]);
      if(!frozen) {
        const stages=row(box);
        stages.classList.add("gm-stages");
        button(stages,l.advance,()=>change("racectl","+1"));
        button(stages,info.paused?l.resume:l.pause,()=>change("racectl",info.paused?"дальше":"пауза"));
        button(stages,l.back_stage,()=>change("racectl","откат"));
        button(stages,l.revert,async()=>{
          if(await confirmAsk(l.revert+"?")) await change("racectl","вернуть");
        });
      }
    } else if(!frozen) {
      if(info.can_revert) button(box,l.previous,()=>change("racectl","прежнее"));
      const {form,submit}=masterChoice(box,"gm-transform",l.transform,info.targets,"",
        value=>act("edit",{op:"racetf",value,pace:pace.value}));
      const pace=control(form,l.pace,"select");
      for(const [key,caption] of [["быстро",l.one_day],["медленно",l.three_days],["сразу",l.instant_change]])
        node(pace,"option","",caption).value=key;
      form.append(submit);
      submit.textContent=l.transform;
      submit.setAttribute("aria-label",l.transform);
    }
    node(box,"h4","",l.ancestry_signs);
    const traits=row(box);
    traits.classList.add("gm-traits");
    for (const key of info.all_entries) {
      const on=info.entries.includes(key);
      if(frozen && !on) continue;
      const b=button(traits,info.sign_labels[key],()=>change("raceentry",key));
      b.setAttribute("aria-pressed",String(on));
      b.disabled=frozen;
    }
    node(box,"h4","",l.ancestry_fields);
    const fields=node(box,"div","gm-features");
    if(!frozen) node(fields,"small","muted",l.ancestry_clear);
    for (const feature of info.fields) {
      if(frozen) {
        if(feature.own) text(fields,feature.label+" · "+feature.value);
        continue;
      }
      const form=formFor(fields,()=>{
        const value=input.value.trim();
        return value ? {op:"racefield",field:feature.name,value} : null;
      });
      const input=control(form,feature.label);
      input.value=feature.value;
      input.maxLength=120;
      input.required=true;
      node(form,"button","gm-btn",mini.gm_save).setAttribute("aria-label",mini.gm_save+" · "+feature.label);
    }
  }
  function campaignOptions() {
    const e=s.edit, l=e?.master_labels, p=s.party_life;
    if(!l || !p || s.combat || s.ended) return;
    const box=masterEditor(body,l.party,"gm-campaign-options");
    button(box,l.mode.replace("{}",p.mode_label),()=>act("party_mode"));
    masterChoice(box,"gm-era",l.era,e.eras.map(key=>({key,label:e.era_labels[key]})),e.era,
      value=>act("edit",{op:"era",value}));
    if(e.fiats?.length) masterChoice(box,"gm-currency",l.currency,
      e.fiats.map(key=>({key,label:key})),e.currency,value=>act("edit",{op:"currency",value}));
    masterChoice(box,"gm-cast",l.cast,p.people_modes,p.people,value=>act("people_mode",{value}));
    const {form,select}=masterChoice(box,"gm-conduct",l.style,p.presets,p.preset,
      value=>act("conduct_preset",{value}));
    const about=node(form,"small","muted");
    about.setAttribute("aria-live","polite");
    select.onchange=()=>{about.textContent=p.presets.find(item=>item.key===select.value)?.about||"";};
    select.onchange();
    button(box,l.default_style,()=>act("conduct_reset"),"gm-btn gm-default-style");
    for(const group of p.conduct) {
      const detail=masterEditor(box,group.title,"gm-conduct-"+group.key);
      detail.classList.add("gm-settings");
      const options=row(detail);
      for(const item of group.items)
        button(options,item.label,()=>act("conduct_toggle",{value:item.key}))
          .setAttribute("aria-pressed",String(item.on));
    }
    const topics=masterEditor(box,l.topics,"gm-topics");
    const all=row(topics);
    for(const [key,label] of Object.entries(mini.gm_themes))
      button(all,label,()=>act("theme_toggle",{value:key}))
        .setAttribute("aria-pressed",String(p.themes.some(item=>item.key===key)));
  }
  function leisure(book) {
    if(!book?.games?.length) return;
    const l=book.labels;
    const box=masterEditor(body,l.title,"gm-leisure");
    if(book.last) text(box,book.last);
    text(box,l.rules);
    text(box,[l.available,book.available,book.unit].join(" "));
    if(!book.available) return;
    const form=node(box,"form","gm-setup");
    const game=control(form,l.game,"select");
    for(const op of book.games) game.add(new Option(l[op],op));
    const stake=control(form,l.stake);
    stake.type="number";
    stake.inputMode="numeric";
    stake.required=true;
    stake.min="1";
    stake.max=String(book.available);
    const submit=node(form,"button","btn",l.play);
    form.onsubmit=async e=>{
      e.preventDefault();
      if(submit.disabled || busy) return;
      const operation=game.value, amount=stake.valueAsNumber;
      if(!Number.isInteger(amount) || amount<1 || amount>book.available) return;
      submit.disabled=true;
      try {
        const quote=[h.name,l[operation],l.stake+" "+amount+" "+book.unit].join(" · ");
        if(await confirmAsk(quote+"?") && form.isConnected)
          await act("leisure",{operation,amount,tag:book.tag});
      } finally { submit.disabled=false; }
    };
  }
  function handoff(parent,item,label) {
    const book=s.handoff;
    if (!book?.recipients?.length || !allowed.includes("handoff")) return;
    const box=editor(parent,book.title,"gm-handoff");
    const choices=node(box,"div","gm-setup");
    const select=control(choices,book.recipient,"select");
    for(const target of book.recipients) node(select,"option","",target.name).value=target.token;
    button(choices,book.confirm,async()=>{
      const target=book.recipients.find(row=>row.token===select.value);
      if(target && await confirmAsk([h.name+" → "+target.name,label+" × 1"].join("\n")) && box.isConnected)
        await act("handoff_move",{item,target:target.token});
    });
  }
  function character() {
    const stats=card(body,h.name);
    text(stats,h.role);
    album();
    if (allowed.includes("train")) {
      text(stats,t[79]+" · "+(s.fitness||0)+"/100");
      const times=row(stats);
      for(const n of [30,60,90]) button(times,n+" "+t[80],()=>act("train "+n));
    }
    if (h.mana_max>0) {
      const book=card(body,t[81]+" · "+h.mana+"/"+h.mana_max+" MP");
      if(allowed.includes("learn")) send(book,t[82],value=>"learn "+value,"spell");
      if(allowed.includes("cast") && !s.combat) send(book,t[83],value=>"cast "+value,"spell");
      for (const [name,spell] of Object.entries(s.spells||{})) {
        const controls=row(book);
        text(controls,[name,spell.school,spell.cost+" MP"].filter(Boolean).join(" · "));
        if(allowed.includes("cast")&&!s.combat) button(controls,t[84],()=>act("cast "+name));
        if(allowed.includes("forget")) button(controls,t[85],()=>act("forget "+name));
      }
    }
    const balance=s.economy?.mode==="barter" ? "" : " · "+[t[55],h.money,s.economy?.unit || s.edit?.currency].filter(Boolean).join(" ");
    text(stats,t[18]+" "+h.hp+"/"+h.hp_max+balance);
    if(s.mode==="open") text(stats,t[19]+" "+sim.account+" · "+t[20]+" "+sim.debt+" · "+t[63]+" "+sim.reputation);
    for (const status of [...(h.injury_lines||[]),...(h.effect_lines||[])]) text(stats,status);
    for (const need of h.needs||[]) {
      const label=node(stats,"label","gm-need",need.label || need.name);
      const bar=node(label,"progress",""); bar.max=100; bar.value=need.value;
      node(label,"span","",need.value);
    }
    const canEquip=!s.ended && (!s.combat || s.whose_turn===h.name);
    if (s.harvest_line) text(stats,s.harvest_line);
    if (s.household_line) for(const line of s.household_line.split("\n")) text(stats,line);
    if (s.kinship_line) for(const line of s.kinship_line.split("\n")) text(stats,line);
    if (s.reputation_line) for(const row of s.reputation_line.split("\n")) text(stats,row);
    if (s.neighborhood_line) text(stats,s.neighborhood_line);
    if (s.pet_line) text(stats,s.pet_line);
    if (s.hobby_line) text(stats,s.hobby_line);
    leisure(s.leisure);
    for(const note of s.wear_status||[]) text(stats,note);
    if (s.mode==="open") { nameEditor(); familyEditor(); contactsEditor(); traditionEditor(); personalDetails(); styleEditor(); ancestry(); heroDiary(); recovery(); }
    workshop(s.workshop);
    if (s.mode==="open" && h.wardrobe?.labels) wardrobe(h.wardrobe);
    entries(t[22],h.items,(p,x)=>{
      const label=s.workshop?.materials?.find(item=>item.name===x.name)?.label || x.name;
      text(p,label+" × "+x.count);
      if (x.category || x.effect) text(p,[x.category,x.effect].filter(Boolean).join(" · "));
      handoff(p,x.name,label);
      if (x.sell_label && allowed.includes("sell")) button(p,x.sell_label,()=>act("sell_item",{item:x.name}));
      if(allowed.includes("store")) button(p,t[70],()=>act("store "+x.name));
      if(canEquip && s.mode==="open" && (x.usable ?? ["ration","bandage"].includes(x.name))) button(p,t[25],()=>act("use",{item:x.name}));
    });
  }
  function workshop(book) {
    if (!book?.title) return;
    const block=card(body,book.title);
    block.classList.add("gm-workshop");
    for (const recipe of book.recipes) {
      const entry=node(block,"div","gm-recipe");
      node(entry,"strong","",recipe.name);
      text(entry,recipe.summary);
      if (recipe.ready) {
        button(entry,book.make+" · "+recipe.name,()=>act("workshop_make",{item:recipe.name}));
      }
    }
    const details=node(block,"details","gm-more");
    node(details,"summary","",book.add);
    const form=node(details,"form","gm-setup");
    const result=control(form,book.result);
    result.required=true;
    result.minLength=2;
    result.maxLength=80;
    result.pattern="[^|;]+";
    const duration=control(form,book.duration);
    duration.type="number";
    duration.min=1;
    duration.max=1440;
    duration.value=30;
    duration.required=true;
    const skill=control(form,book.ability);
    skill.maxLength=80;
    skill.pattern="[^|]*";
    node(form,"strong","",book.materials_title);
    const counts=[];
    for(const item of book.materials) {
      if(/[;|]/.test(item.name)) continue;
      const count=control(form,item.label+" × "+item.count,"select");
      for(let n=0;n<=item.count;n++) count.append(new Option(String(n),String(n)));
      counts.push([item.name,count]);
    }
    const save=node(form,"button","btn",book.add);
    const refresh=()=>{save.disabled=!counts.some(([,el])=>Number(el.value)>0);};
    form.onchange=refresh;
    refresh();
    form.onsubmit=e=>{
      e.preventDefault();
      const parts=counts.filter(([,el])=>Number(el.value)>0).map(([name,el])=>el.value+"×"+name);
      if(!parts.length || result.value.trim().length<2) return;
      const recipe=[result.value.trim(),parts.join(";"),duration.value,skill.value.trim()].join("|");
      act("workshop_add",{recipe});
    };
    const raw=node(details,"details","gm-more");
    node(raw,"summary","",book.manual);
    text(raw,book.hint);
    text(raw,book.example);
    send(raw,book.add,"workshop_add","recipe");
  }
  function wardrobe(w) {
    const l=w.labels;
    const canEdit=!s.ended && !s.combat && h.hp>0;
    const canEquip=!s.ended && h.hp>0 && (!s.combat || s.whose_turn===h.name);
    // Older daemons sent capability booleans only. An empty list explicitly disables editing.
    const allows=op=>canEdit && (w.operations===undefined ||
      (Array.isArray(w.operations) && w.operations.includes(op)));
    const update=(op,value)=>act("wardrobe",{op,value});
    const panel=card(body,l.back);
    panel.classList.add("gm-wardrobe");
    if (!w.near) text(panel,l.away);
    if(w.weather?.summary) {
      const report=node(panel,"section","gm-clothes gm-outfit-weather");
      node(report,"strong","",w.weather.summary);
      if(canEdit) for(const item of w.weather.actions) {
        node(report,"small","gm-season",item.changes);
        button(report,item.label,()=>update(item.op,""));
      }
    }
    function garments(source,title) {
      if (!w[source].length) return;
      const group=node(panel,"section","gm-clothes gm-"+source);
      node(group,"strong","",title);
      const worn=source==="worn", stored=source==="stash";
      const categories=new Map();
      for(const item of w[source]) {
        let parent=group;
        if(stored && w[source].length>8) {
          if(!categories.has(item.slot)) {
            const count=w[source].filter(x=>x.slot===item.slot).length;
            const title=Object.hasOwn(l.categories,item.slot)?l.categories[item.slot]:item.slot;
            categories.set(item.slot,editor(group,title+" · "+count,"gm-category"));
          }
          parent=categories.get(item.slot);
        }
        const line=row(parent);
        const current=w.worn.find(x=>x.slot===item.slot);
        if(canEquip && !current?.locked && (worn || item.name!==current?.name) && (!stored || w.near)) {
          button(line,worn?item.name+" · "+t[24]:item.name,()=>act(worn?"unwear":"wear",{item:item.name}));
        } else text(line,item.name+(worn && item.locked?" · "+l.locked:""));
        if(canEdit && w.near && !worn) {
          const op=stored?"pack":"store";
          if(allows(op)) button(line,l[op],()=>update(op,item.name));
        }
        if(source==="carried") handoff(line,item.name,item.name);
        if(item.warning) node(line,"small","gm-season",item.warning);
        if(item.dirty) {
          if(canEdit && w.near) button(line,l.wash,()=>act("launder",{value:item.name}));
          else text(line,l.dirty);
        }
      }
    }
    garments("worn",l.worn);
    garments("carried",l.carried);
    garments("stash",l.storage);
    const looks=card(body,l.title);
    if(!w.looks.items.length) {
      text(looks,l.empty);
      if(allows("seed") && w.can_seed) button(looks,l.seed,()=>update("seed",""));
    }
    for(const outfit of w.looks.items) {
      const current=outfit.name===w.looks.current;
      const block=node(looks,"div","gm-entry gm-outfit");
      node(block,"strong","",(current?"✓ ":"")+outfit.name);
      text(block,outfit.items.join(" · "));
      if(!canEdit) continue;
      const controls=row(block);
      if(allows("wear") && !current && outfit.available) button(controls,l.wear,()=>update("wear",outfit.name));
      if(allows("delete")) button(controls,l.delete,()=>{
        if(window.confirm(l.delete+" · "+outfit.name+"?")) return update("delete",outfit.name);
      });
    }
    if(allows("save") && w.can_save) {
      const form=node(looks,"form","gm-look-save");
      const input=node(form,"input","");
      input.placeholder=l.prompt; input.maxLength=40; input.required=true;
      input.setAttribute("aria-label",l.prompt);
      node(form,"button","gm-btn",l.save);
      form.onsubmit=e=>{
        e.preventDefault();
        const value=input.value.trim();
        if(value) update("save",value);
      };
    }
  }
  function editor(parent, title, css) {
    const box=node(parent,"details","gm-editor "+css);
    node(box,"summary","",title);
    return box;
  }
  function formFor(parent, save) {
    const form=node(parent,"form","gm-setup");
    form.onsubmit=e=>{
      e.preventDefault();
      const payload=save();
      if(payload) act("edit",payload);
    };
    return form;
  }
  function control(form, label, tag="input") {
    const line=node(form,"label","",label);
    const input=node(line,tag,"");
    input.setAttribute("aria-label",label);
    if(tag==="input") input.maxLength=300;
    return input;
  }
  function atlas() {
    const place=s.place;
    if(!place?.name) return;
    const map=card(body,mini.gm_map+" · "+place.name);
    if(place.about) text(map,place.about);
    if(place.faction) text(map,mini.gm_faction+" · "+place.faction);
    const visited=new Set(place.visited);
    const destinations=place.known.filter(k=>k!==place.name);
    if(destinations.length){
      const field=node(map,"div","gm-setup");
      const select=control(field,mini.gm_destination,"select");
      for(const dest of destinations)
        node(select,"option","",(visited.has(dest)?"✓ ":"○ ")+dest).value=dest;
      const path=node(field,"div","gm-route");
      select.onchange=()=>{
        path.replaceChildren();
        const dest=select.value;
        const route=Object.hasOwn(place.routes,dest)?place.routes[dest]:null;
        text(path,route?[place.name,...route].join(" → "):mini.gm_no_path);
        if(!place.leave_ok) return;
        if(route?.length) button(path,"→ "+route[0],()=>act("move",{place:route[0]}));
        if(s.map_free && route?.length!==1)
          button(path,mini.gm_direct+" · "+dest,()=>act("move",{place:dest}));
        if(Object.hasOwn(place.trips||{},dest)){
          const offers=place.trips[dest];
          for(const code of ["walk","local","fast"]){
            const offer=offers[code];
            if(offer) button(path,offer.label,()=>act("move",{place:dest+"|"+code}));
          }
        }
      };
      select.onchange();
    }
    if(!s.edit?.map_label) return;
    const box=editor(map,mini.gm_map_edit,"gm-map-edit");
    const form=formFor(box,()=>{
      const fields=[description.value,ways.value,faction.value].map(v=>v.trim());
      if(!select.value) fields.unshift(name.value.trim());
      return {op:"map_place",...(select.value?{name:select.value}:{}),value:fields.join(" | ")};
    });
    const select=control(form,mini.gm_location,"select");
    node(select,"option","",mini.gm_new_place).value="";
    for(const dest of place.known) node(select,"option","",dest).value=dest;
    const name=control(form,mini.gm_name);
    name.maxLength=100;
    const description=control(form,mini.gm_about);
    description.maxLength=500;
    const ways=control(form,mini.gm_exits);
    ways.maxLength=1400;
    const faction=control(form,mini.gm_faction);
    for(const field of [name,description,ways,faction]) field.pattern="[^|]*";
    name.pattern="[^|,]+";
    select.onchange=()=>{
      const key=select.value;
      name.parentElement.hidden=!!key; name.disabled=!!key; name.required=!key;
      const row=key && Object.hasOwn(s.map||{},key)?s.map[key]:{};
      description.value=row.about||"";
      const saved=s.edit.locations.find(site=>site.name===key);
      ways.value=saved?.value.split("|")[1]?.trim()??(row.exits||[]).join(", ");
      faction.value=row.faction||"";
    };
    select.value=place.name;
    select.onchange();
    node(form,"button","btn",mini.gm_save);
    const mode=button(box,(s.map_free?"✓ ":"○ ")+s.edit.travel_label,()=>act("edit",{op:"map_free",value:!s.map_free}));
    mode.setAttribute("aria-pressed",String(!!s.map_free));
  }
  function addPerson() {
    if(s.ended || s.combat) return;
    const box=editor(body,mini.gm_new_person,"gm-add-person");
    const form=formFor(box,()=>({op:"npc",add:1,name:name.value.trim(),who:role.value.trim()}));
    const name=control(form,mini.gm_name);
    name.required=true; name.maxLength=80;
    const role=control(form,mini.gm_role);
    role.maxLength=240;
    node(form,"button","btn",mini.gm_save);
  }
  function person(p,n,trip) {
    const box=editor(p,(n.near?"● ":"○ ")+(n.full||n.name),"gm-person");
    const entry=s.edit?.npcs?.find(item=>item.name===n.name);
    for(const detail of n.card.slice(trip ? 2 : 1)) text(box,detail);
    if(!entry || s.ended || s.combat) return;
    const edit=editor(box,mini.gm_edit_card,"gm-edit-person");
    const fields=[
      [mini.gm_role,"npc","who",entry.who], [mini.gm_bond,"npc","bond",entry.bond],
      [mini.gm_attitude,"npc","points",entry.attitude_points ?? Math.round(entry.attitude*10)], [mini.gm_goal,"npcwants","value",entry.goal],
      [mini.gm_born,"birthday","value",entry.birthday]
    ];
    const columns={"голос":"voice","мысли":"thinks","место":"place","поза":"pose"};
    for(const [key,label] of Object.entries(s.edit.field_labels)){
      const content=columns[key]?entry[columns[key]]:entry.axes[key]??entry.card[key];
      fields.push([label,"npccard","value",content,key]);
    }
    const form=formFor(edit,()=>{
      const [,op,attr,,field]=fields[Number(select.value)];
      return {op,name:n.name,[attr]:input.value.trim(),...(field?{field}:{})};
    });
    const select=control(form,mini.gm_field,"select");
    fields.forEach(([label],index)=>{node(select,"option","",label).value=index;});
    const input=control(form,mini.gm_value);
    const hint=node(form,"small","",s.people.trip_hint || "");
    select.onchange=()=>{
      const [,op,attr,value,field]=fields[Number(select.value)];
      hint.hidden=field!=="занятие" || !s.people.trip_hint;
      input.value=value??"";
      input.required=op==="npc" && attr==="value";
      input.maxLength=["to_contact","to_hero"].includes(field)?60:
        field==="инвентарь"?12000:op==="npc"?240:300;
    };
    select.onchange();
    node(form,"button","btn",mini.gm_save);
    const mark=button(edit,(entry.key?"★ ":"☆ ")+mini.gm_key_person,()=>act("edit",{op:"npc",name:n.name,key:"toggle"}));
    mark.setAttribute("aria-pressed",String(!!entry.key));
    button(edit,mini.gm_forget_person,async()=>{
      if(await confirmAsk(mini.gm_forget_person+" · "+n.name+"?"))
        await act("edit",{op:"npc",name:n.name,delete:1});
    });
  }
  function world() {
    if(allowed.includes("retrieve")) {
      entries(t[72],Object.entries(s.storage?.[s.location]||{}),(p,[item,count])=>{
        button(p,t[71]+" · "+item+" × "+count,()=>act("retrieve "+item));
      });
    }
    atlas();
    if(s.phone) {
      const mail=card(body,s.phone.icon+" "+s.phone.screen);
      if(!s.ended && !s.combat && !s.awaiting_hero) {
        const select=control(node(mail,"div","gm-setup"),mini.gm_medium,"select");
        ["auto","phone","post","terminal"].forEach((method,i)=>{
          const option=node(select,"option","",mini.gm_channels[i]);
          option.value=method;
          option.selected=method===s.phone.selection;
        });
        select.onchange=async()=>{
          await act("edit",{op:"medium",value:select.value});
          if(select.isConnected) select.value=s.phone.selection;
        };
      }
      if(s.phone.send_why) text(mail,s.phone.send_why);
    }
    addPerson();
    if (!s.ended && Object.keys(sim.emotions || {}).length) {
      button(body,mini.knowledge.emotion_clear,async()=>{
        if(await confirmAsk(mini.knowledge.emotion_confirm)) {
          act("records",{text:mini.knowledge.emotion_reset});
        }
      });
    }
    const meet=s.people.meetings;
    if(meet && s.edit && !s.ended && !s.combat && sim.nearby?.length) {
      const box=node(editor(body,meet.title,"gm-meetings"),"div","gm-setup");
      const here=sim.nearby.map(name=>sim.meetings?.[name]);
      if(here.some(row=>row && (!row.hero_knows || !row.npc_knows))) {
        button(box,meet.both,()=>act("records",{text:meet.learn}));
      }
      if(here.some(row=>!row || row.hero_knows || row.npc_knows || row.heard || row.nickname)) {
        button(box,meet.reset,async()=>{
          if(await confirmAsk(meet.ask) && box.isConnected) await act("records",{text:meet.forget});
        });
      }
    }
    const dialogue=s.people.dialogue;
    if (!s.ended && dialogue) {
      for(const [field,items] of [["quotes",sim.recent_lines],["initiative",sim.recent_initiative]]) {
        if(!Object.keys(items || {}).length) continue;
        button(body,dialogue["clear_"+field],async()=>{
          if(await confirmAsk(dialogue["confirm_"+field])) {
            act("records",{text:dialogue["reset_"+field]});
          }
        });
      }
    }
    entries(t[26],s.people.npcs,(p,n)=>{
      const away=Object.hasOwn(sim.absent||{},n.name) ? sim.absent[n.name] : null;
      person(p,n,away?.until);
      if(away?.until) text(p,n.card[1]);
      else text(p,[n.who,away ? mini.knowledge.company[away.status] : n.location].filter(Boolean).join(" · "));
      const visit=sim.visits?.find(v=>v.name===n.name);
      if(visit) text(p,[visit.reason,visit.remaining+" "+mini.visits.left].join(" · "));
      if(Object.hasOwn(sim.last_seen||{},n.name)) {
        const seen=sim.last_seen[n.name];
        text(p,mini.knowledge.last_seen.replace("{ago}",String(seen.ago)).replace("{place}",()=>seen.place));
      }
      const plan=Object.hasOwn(sim.routines||{},n.name) ? sim.routines[n.name] : null;
      if(plan?.activity) text(p,plan.activity);
      if(plan || (allowed.includes("schedule") && !n.dead)){
        const details=node(p,"details","gm-plan");
        node(details,"summary","",mini.gm_timetable);
        if(allowed.includes("schedule") && !n.dead){
          const edit={op:"npc_schedule",name:n.name};
          const input=send(details,mini.gm_plan_hint,"edit","value",edit);
          if(n.routine && n.routine!=="auto") input.value=n.routine;
          const buttons=row(details);
          if(new Set([...(s.place?.known||[]),...(n.places||[]),...Object.keys(s.map||{})]).size>1)
            button(buttons,mini.gm_plan_auto,()=>act("edit",{...edit,value:"auto"}));
          if(plan)button(buttons,mini.gm_plan_clear,()=>act("edit",{...edit,value:"clear"}));
        }
        let day,date;
        for(const e of plan?.ahead || []) {
          if(date!==e.date){
            day=node(details,"details","gm-day");
            day.open=date===undefined;
            date=e.date;
            node(day,"summary","",date);
          }
          text(day,[e.time,e.place,e.activity].filter(Boolean).join(" · "));
        }
      }
      const project=n.project;
      if(project || (allowed.includes("plan") && !n.dead)){
        const box=node(p,"details","gm-project");
        const count=project?.steps.length || 0;
        const progress=count ? " · "+project.done+"/"+count : "";
        node(box,"summary","",mini.gm_project+progress);
        if(project){
          text(box,project.goal);
          for(const [i,step] of project.steps.entries()){
            text(box,(i<project.done?"✓ ":i===project.done?"→ ":"· ")+step);
          }
          if(project.done<count){
            const left=project.since+project.pace-sim.minutes;
            text(box,mini.gm_next_step+" · "+Math.max(0,left));
          }
        }
        if(allowed.includes("plan") && !n.dead){
          const edit={op:"npc_plan",name:n.name};
          if(!project){
            send(box,mini.gm_project_hint,"edit","value",edit);
            if(n.can_plan) button(box,mini.gm_draft_steps,async()=>{
              if(await confirmAsk(mini.gm_draft_share)) act("npc_generate",{name:n.name});
            });
          } else {
            const controls=row(box);
            if(project.done<count) button(controls,mini.gm_advance,()=>act("edit",{...edit,value:"+1"}));
            button(controls,mini.gm_remove_plan,async()=>{
              if(await confirmAsk(mini.gm_remove_plan+"?")) act("edit",{...edit,value:"-"});
            });
          }
        }
      }
      if(n.near && allowed.includes("talk")) button(p,t[27],()=>act("talk "+n.name));
      if(s.phone?.pending?.[n.name]) text(p,t[88]);
      if(s.phone?.send_ok && s.phone.contacts.includes(n.name) && !n.dead) send(p,t[45],"phone_send","text",{name:n.name});
    });
    entries(t[46],s.phone?.inbox?.slice(-10).reverse(),(p,m)=>{
      const at=m["в"];
      const clock=Math.floor(at/1440)+1+" · "+String(Math.floor(at/60)%24).padStart(2,"0")+":"+String(at%60).padStart(2,"0");
      text(p,clock+" · "+(m["от"]?"← "+m["от"]:"→ "+m["кому"]));
      text(p,m["текст"]);
    });
    const book=s.membership;
    if(book?.title) {
      const box=masterEditor(body,book.title,"gm-factions");
      const offer=(entry,item,label)=>button(entry,label,async()=>{
        if(await confirmAsk([h.name,item.name,item.label,item.detail].join("\n")) && entry.isConnected)
          await act("membership_move",{choice:item.command});
      });
      for(const group of book.groups) {
        const entry=masterEditor(box,group.name,"gm-faction");
        entry.dataset.gmDetail="guild:"+group.name;
        entry.open=opened.includes(entry.dataset.gmDetail);
        for(const line of group.detail.split("\n")) text(entry,line);
        const actions=node(entry,"div","gm-guild-actions");
        for(const item of Object.values(group.offers)) offer(actions,item,item.label);
      }
      if(book.presets.length) {
        const create=masterEditor(box,book.spawn,"gm-new-faction");
        const actions=node(create,"div","gm-guild-actions");
        for(const item of book.presets) offer(actions,item,item.name);
      }
    } else entries(t[32],Object.entries(s.groups||{}),(p,[k,v])=>text(p,k+" · "+v["цель"]+" · "+v["влияние"]));
    if (!body.childNodes.length) text(body,t[36]);
  }
  function storyEditor() {
    if(!s.story_line) return;
    const section=card(body);
    node(section,"strong","gm-story-line",s.story_line);
    if(!s.edit?.story_labels) return;
    const box=editor(section,mini.gm_setup,"gm-story-editor");
    if(!s.freeplay) {
      button(box,mini.gm_story_free,()=>act("edit",{op:"story_mode",value:true}));
    } else if(s.paused_objective) {
      button(box,mini.gm_story_goal+" · "+s.paused_objective,()=>act("edit",{op:"story_mode",value:false}));
    }
    const goal=formFor(box,()=>field.value.trim()?{op:"story_goal",value:field.value.trim()}:null);
    const field=control(goal,mini.gm_story_objective);
    field.required=true;
    field.maxLength=1600;
    field.value=s.objective || s.paused_objective || "";
    node(goal,"button","btn",s.freeplay?mini.gm_story_goal:t[16]);
    const end=node(box,"form","gm-setup");
    const outcome=control(end,mini.gm_story_outcome);
    outcome.required=true;
    outcome.maxLength=590;
    node(end,"button","gm-btn",mini.gm_story_finish);
    end.onsubmit=async event=>{
      event.preventDefault();
      const value=outcome.value.trim();
      if(value && await confirmAsk(mini.gm_story_confirm) && end.isConnected)
        await act("edit",{op:"story_end",value});
    };
  }
  function singleField(parent,label,value,limit,save) {
    const form=formFor(parent,()=>{
      const next=input.value.trim();
      return next && next!==value ? save(next) : null;
    });
    const input=control(form,label);
    input.required=true;
    input.maxLength=limit;
    input.value=value;
    node(form,"button","gm-btn",mini.gm_save).setAttribute("aria-label",mini.gm_save+" · "+label);
    return input;
  }
  function styleEditor() {
    const styles=s.edit?.beauty;
    if(!styles||s.awaiting_hero) return;
    const l=mini.master;
    const box=masterEditor(body,l.beauty+" · "+h.name,"gm-beauty");
    const frozen=s.ended||s.combat;
    const name=key=>Object.hasOwn(mini.style,key)?mini.style[key]:key;
    const lock=active=>active?l.unlock:l.lock;
    for(const face of [true,false]) {
      const title=face?l.makeup:l.nails, op=face?"makeup":"nails";
      const slots=face?styles.slots:styles.nails;
      const apply=patch=>act("edit",{op,...patch});
      node(box,"h3","",title);
      if(!frozen) {
        const presets=row(box);
        for(const item of face?styles.looks:styles.nail_looks)
          button(presets,name(item.key),()=>apply({look:item.key}));
      }
      for(const slot of slots) {
        const label=name(slot.key||slot.label);
        const current=slot.value_key??slot.value;
        node(box,"p","",label+(slot.perm?" · "+l.permanent:""));
        if(frozen) {
          text(box,name(current)||l.blank);
          continue;
        }
        const group=row(box);
        group.setAttribute("role","group");
        group.setAttribute("aria-label",label);
        const part=face?{slot:slot.key}:{field:slot.key};
        for(const value of ["-",...(slot.option_keys||slot.options)]) {
          const label=value==="-"?l.blank:name(value);
          const choice=button(group,label,()=>apply({...part,value}));
          choice.setAttribute("aria-label",label);
          choice.setAttribute("aria-pressed",String((current||"-")===value));
        }
        if(face&&slot.value) button(group,lock(slot.perm)+" · "+label,()=>apply({...part,perm:1}));
      }
      if(frozen || !slots.some(item=>item.value)) continue;
      const controls=row(box);
      if(!face) button(controls,lock(styles.nails_perm)+" · "+title,()=>apply({perm:1}));
      button(controls,face?l.wash_face:l.nails_off,()=>apply(face?{wash:1}:{clear:1}));
    }
  }
  function newStoryEntry(box,hint,kind,limits) {
    const form=formFor(box,()=>{
      const parts=fields.map(input=>input.value.trim());
      if(!parts[0]) return null;
      return {op:"story",kind,value:parts.join(" | ")};
    });
    const fields=hint.split("|").map((part,i)=>{
      const input=control(form,part.trim());
      input.required=i===0;
      input.maxLength=limits[i];
      input.pattern="[^\\x7c]*";
      if(i===0) {
        input.minLength=3;
        input.pattern="[^!+\\x7c\\x2d][^\\x7c]*";
      }
      return input;
    });
    node(form,"button","gm-btn",mini.gm_save);
  }
  function traditionEditor() {
    const l=s.edit?.household;
    if(!l || s.ended || s.combat || s.awaiting_hero) return;
    const box=masterEditor(body,l.ritual+" · "+l.title,"gm-traditions");
    const form=node(box,"form","gm-setup");
    const field=control(form,l.new);
    field.required=true;
    field.maxLength=100;
    field.pattern="[^\\x7c]+";
    node(form,"button","gm-btn",mini.gm_save);
    form.onsubmit=e=>{
      e.preventDefault();
      if(field.value.trim()) act("edit",{op:"tradition",kind:"add",value:field.value.trim()});
    };
    const adjust=row(box);
    for(const [value,label] of [["warm","+10"],["cold","−10"]]) {
      const btn=button(adjust,label,()=>act("edit",{op:"home_warmth",value}));
      btn.setAttribute("aria-label",l.title+" "+label);
    }
    for(const value of l.items) {
      const actions=row(box);
      node(actions,"span","",value);
      button(actions,l.remove,async()=>{
        if(await confirmAsk(l.remove+" · "+value+"?")) await act("edit",{op:"tradition",kind:"remove",value});
      });
    }
  }
  function nameEditor() {
    const card=s.edit?.surname;
    if (!card || (!card.line && !Object.keys(card.choices).length)) return;
    const box=masterEditor(body,card.title+" · "+h.name,"gm-surname");
    if (card.line) for (const line of card.line.split("\n")) text(box,line);
    if (s.ended || s.combat || s.awaiting_hero) return;
    for (const [value,label] of Object.entries(card.choices)) {
      button(node(box,"div","gm-row"),label,async()=>{
        if (await confirmAsk(h.name+" · "+label+"?")) await act("edit",{op:"surname",value});
      });
    }
  }
  function contactsEditor() {
    const c=s.edit?.contacts;
    if(!c || c.owner!==h.name || s.awaiting_hero) return;
    const box=masterEditor(body,c.title+" · "+h.name,"gm-contacts");
    const writable=!s.ended && !s.combat;
    const send=data=>act("edit",{op:"contacts",...data});
    async function remove(data,label,edges) {
      const preview=edges.slice(0,6).map(r=>r.text);
      if(edges.length>6) preview.push("+"+(edges.length-6));
      if(await confirmAsk([c.confirm+" · "+h.name,label,...preview].join("\n")))
        await send({...data,confirm:true});
    }
    if(!c.edges.length) text(box,c.empty);
    const main=new Set(c.rivals);
    const pair=r=>r.left+" → "+r.right;
    const rows=c.edges.slice().sort((a,b)=>Number(main.has(pair(b)))-Number(main.has(pair(a))));
    if(main.size) node(box,"strong","",c.rivals_title);
    for(const item of main) if(!rows.some(r=>pair(r)===item)) text(box,item);
    let previous=main.size>0;
    for(const edge of rows) {
      if(previous && !main.has(pair(edge))) {
        node(box,"strong","",mini.knowledge.relation);
        previous=false;
      }
      const {left,right}=edge;
      const line=node(box,"div","gm-contact"+(main.has(pair(edge))?" gm-rival":""));
      text(line,edge.text);
      if(writable) button(line,c.remove,()=>remove({value:"remove",left,right},c.remove,[edge]));
    }
    if(!writable) return;
    const form=node(box,"form","gm-setup");
    const pick=(title,items)=>{
      const field=control(form,title,"select");
      for(const [k,v] of items) node(field,"option","",v).value=k;
      return field;
    };
    const people=s.edit.npcs.map(p=>[p.name,p.name]);
    const left=pick(c.source,people);
    const right=pick(c.target,people);
    const role=pick(mini.knowledge.relation,Object.entries(c.roles));
    const tone=pick(mini.knowledge.tone,c.tone.map((t,i)=>[["","-2","0","2"][i],t]));
    node(form,"button","gm-btn",c.add);
    const outgoing=()=>c.edges.filter(item=>item.left===left.value);
    const drop=button(row(box),c.drop,()=>remove({value:"drop",left:left.value},c.drop,outgoing()));
    left.onchange=()=>{
      for(const opt of right.options) opt.disabled=opt.value===left.value;
      if(right.value===left.value || !right.value) right.value=people.find(([k])=>k!==left.value)[0];
      drop.hidden=outgoing().length<2;
      drop.textContent=c.drop+" · "+left.value+" ("+outgoing().length+")";
    };
    left.onchange();
    form.onsubmit=async e=>{
      e.preventDefault();
      const data={value:"add",left:left.value,right:right.value,role:role.value};
      if(tone.value) data.warmth=Number(tone.value);
      await send(data);
    };
    if(c.edges.length) button(row(box),c.clear,()=>remove({value:"clear"},c.clear,c.edges));
  }
  function familyEditor() {
    const l=s.edit?.kinship;
    if(!l || s.ended || s.combat || s.awaiting_hero || !s.edit.npcs?.length) return;
    const box=masterEditor(body,l.title+" · "+h.name,"gm-kinship");
    const form=node(box,"form","gm-setup");
    const field=(label,entries)=>{
      const picker=control(form,label,"select");
      for(const [key,title] of entries) node(picker,"option","",title).value=key;
      return picker;
    };
    const person=field(t[26],s.edit.npcs.map(p=>[p.name,p.name]));
    const role=field(l.role,[["","—"],...Object.entries(l.roles)]);
    role.required=true;
    const basis=field(l.basis,[["",l.auto],...Object.entries(l.bases)]);
    const aware=node(form,"label","gm-kin-aware");
    const unknown=node(aware,"input");
    node(aware,"span","",l.unknown);
    unknown.type="checkbox";
    node(form,"button","gm-btn",mini.gm_save);
    const adjustments=row(form);
    for(const value of ["warmth","tension"]) {
      button(adjustments,l[value]+" +10",()=>act("edit",{op:"family_adjust",name:person.value,value}));
    }
    const remove=button(form,l.remove,async()=>{
      if(await confirmAsk(l.remove+" · "+h.name+" — "+person.value+"?"))
        await act("edit",{op:"kinship",name:person.value,value:"remove"});
    });
    function limitBasis() {
      const blood=basis.querySelector('option[value="blood"]');
      blood.disabled=!!role.value && !l.blood_roles.includes(role.value);
    }
    person.onchange=()=>{
      const row=Object.hasOwn(l.rows,person.value)?l.rows[person.value]:null;
      role.value=row?.role||"";
      basis.value=row?.basis||"";
      unknown.checked=row?.mutual===false;
      adjustments.hidden=!row;
      remove.hidden=!row;
      limitBasis();
    };
    role.onchange=()=>{basis.value="";limitBasis();};
    person.onchange();
    form.onsubmit=e=>{
      e.preventDefault();
      if(role.value) act("edit",{op:"kinship",name:person.value,value:role.value,kind:basis.value,mutual:!unknown.checked});
    };
  }
  function personalDetails() {
    if(!s.edit?.identity || s.awaiting_hero) return;
    const l=mini.master;
    const box=masterEditor(body,l.look+" · "+h.name,"gm-personal");
    const frozen=s.ended||s.combat;
    for(const [key,label] of Object.entries({role:l.role,status:l.standing,aka:l.alias,look:l.look,pose:l.pose,makeup:l.makeup,backstory:l.backstory})) {
      const value=h[key]||"";
      if(frozen) {
        if(value) text(box,label+" · "+value);
      } else {
        const field=singleField(box,label,value,500,value=>({op:"text",field:key,value}));
        field.dataset.field=key;
      }
    }
    const options=[["мужчина",l.id_man],["женщина",l.id_woman],["путается",l.id_unsure],["по телу",l.id_auto]];
    const current=s.edit.identity.value||"по телу";
    if(frozen) {
      text(box,l.identity+" · "+(options.find(([v])=>v===current)?.[1]||current));
      return;
    }
    masterChoice(box,"gm-identity",l.identity,options.map(([key,label])=>({key,label})),current,
      value=>act("edit",{op:"identity",value}));
    if(s.edit.npcs?.length) {
      const contacts=masterEditor(box,l.id_contacts,"gm-id-contacts");
      for(const person of s.edit.npcs) {
        const line=row(contacts);
        node(line,"strong","",person.name);
        const knows=!!person.identity_knows;
        button(line,knows?l.id_yes:l.id_no,()=>act("edit",{
          op:"identity_npc",name:person.name,knows:knows?"нет":"да"
        })).setAttribute("aria-pressed",String(knows));
      }
    }
  }
  function storyBoard() {
    const l=mini.master;
    const editable=!s.ended&&!s.combat&&!s.awaiting_hero;
    const story=(kind,value)=>({op:"story",kind,value});
    const quest=value=>story("задание",value);
    const quests=card(body,t[28]);
    if(editable) {
      const add=masterEditor(quests,"＋ "+t[28],"gm-new-quest");
      newStoryEntry(add,l.new_quest,"задание",[100,174,220]);
    }
    const closed={"завершено":l.completed,"провалено":l.failed,"в архиве":l.archived};
    if(!(s.quests||[]).some(q=>!Object.hasOwn(closed,q["статус"]))) text(quests,l.no_quests);
    for(const q of s.quests||[]) {
      const title=q["название"], state=q["статус"], stages=q["этапы"]||[];
      const done=Object.hasOwn(closed,state);
      const box=masterEditor(quests,title+(done?" · "+closed[state]:""),"gm-quest");
      box.dataset.gmDetail="quest:"+JSON.stringify([title,q.id,q["создано"]]);
      box.open=opened.includes(box.dataset.gmDetail);
      if(q["описание"]) text(box,q["описание"]);
      for(const step of stages) {
        const phase=step["статус"];
        const mark=({"готово":"✓","текущий":"→","провалено":"×","пропущено":"–"})[phase]||"·";
        text(box,mark+" "+step["текст"]);
        if(step["поручено"]) node(box,"small","",l.assigned.replace("{}",()=>step["поручено"]));
      }
      if(done||!editable) continue;
      const has=state=>stages.some(x=>x["статус"]===state);
      if(has("текущий")) singleField(box,l.assign,"",60,v=>quest("поручить "+title+" | "+v));
      singleField(box,l.new_step,"",180,v=>quest("этап "+title+" | "+v));
      const actions=row(box);
      if(has("текущий")||has("ожидает")) button(actions,l.step,()=>act("edit",quest("шаг "+title)));
      for(const [op,label] of [["+ ",l.complete],["! ",l.fail]]) {
        button(actions,label,async()=>{
          if(await confirmAsk(label+" · "+title+"?")&&box.isConnected) await act("edit",quest(op+title));
        });
      }
    }
    const clues=card(body,t[29]);
    if(editable) {
      const add=masterEditor(clues,"＋ "+t[29],"gm-new-clue");
      newStoryEntry(add,l.new_clue,"зацепка",[100,274,120]);
      if(s.clues?.length>1) {
        const link=formFor(clues,()=>story("зацепка","связать "+a.value+" | "+b.value));
        link.classList.add("gm-link");
        const [a,b]=[1,2].map(i=>{
          const select=control(link,t[29]+" "+i,"select");
          for(const x of s.clues) node(select,"option","",x["название"]).value=x["название"];
          return select;
        });
        b.selectedIndex=1;
        const submit=node(link,"button","gm-btn",l.link_clues.split(/[|　]/)[0].trim());
        a.onchange=b.onchange=()=>{submit.disabled=a.value===b.value;};
      }
    }
    for(const [a,b] of s.clue_links||[]) text(clues,a+" ↔ "+b);
    for(const x of s.clues||[]) {
      const name=x["название"], state=x["статус"];
      const p=node(clues,"div","gm-entry gm-clue");
      const status=state==="подтверждена"?l.verified:state==="опровергнута"?l.refuted:l.unverified;
      node(p,"strong","",name+" · "+status);
      text(p,[x["описание"],x["источник"]==="неизвестен"?"":x["источник"]].filter(Boolean).join(" · "));
      if(editable) {
        if(state!=="подтверждена") button(p,t[30],()=>act("clue_confirm",{name}));
        if(state!=="опровергнута") button(p,t[31],()=>act("clue_refute",{name}));
      }
    }
  }
  function journal() {
    const status=key=>s.journal_status?.[key] || key;
    storyEditor();
    if (s.can_undo) button(body,t[34],()=>act("turn_undo"));
    if (s.snapshots?.length>1) {
      const block=node(body,"details","gm-more");
      node(block,"summary","",t[77]);
      s.snapshots.forEach((entry,i)=>{
        const row=node(block,"details","gm-entry");
        node(row,"summary","",[entry.actor,entry.action,entry.place].filter(Boolean).join(" · "));
        button(row,t[78]+" (−"+(i+1)+")",()=>act("turn_undo",{steps:i+1}));
      });
    }
    if (!s.ended) {
      const block=node(body,"details","gm-more");
      node(block,"summary","",t[75]);
      const form=node(block,"form","gm-card");
      const records=node(form,"textarea","");
      records.setAttribute("aria-label",t[75]);
      records.placeholder=t[76];
      if(allowed.includes("npc_learn")) text(form,mini.knowledge.witness_example);
      if(s.people?.npcs?.length) text(form,mini.knowledge.emotion_example);
      if(s.people?.meetings) text(form,s.people.meetings.example);
      if(s.edit?.address_hint) text(form,s.edit.address_hint);
      if(s.people?.meetings?.address_example) text(form,s.people.meetings.address_example);
      if(s.people?.npcs?.length && s.people.dialogue) text(form,s.people.dialogue.example);
      records.maxLength=4096;
      records.required=true;
      node(form,"button","btn",t[16]);
      form.onsubmit=e=>{
        e.preventDefault();
        if (records.value.trim()) act("records",{text:records.value.trim()});
      };
    }
    storyBoard();
    entries(t[33],s.lore,(p,x)=>{
      text(p,x.text+" · "+status(x.pinned ? "pinned" : x.status));
      for(const [a,i] of [["confirm",30],["pin",60],["dispute",61]])
        button(p,t[i],()=>act("canon_"+a,{id:x.id}));
    });
    const recent=s.history.filter(x=>x.action!=="gm_note" || x.minute!==undefined);
    const first=recent.slice(-15).reverse();
    const before=first.at(-1)?.turn ?? s.revision+1;
    if (!first.length && !s.journal_archive) return;
    const log=card(body,t[13]);
    log.classList.add("gm-journal");
    const list=node(log,"div");
    function append(items) {
      for (const item of items) {
        const entry=node(list,"div","gm-entry");
        node(entry,"small","eyebrow",item.caption || item.action);
        text(entry,item.text);
      }
    }
    append(first);
    if (first.length===recent.length && !s.journal_archive) return;
    let cursor=before;
    const more=button(log,"‹ "+mini.more,async()=>{
      const page=await api("game",{party:key,before:cursor,revision:s.revision});
      if (epoch!==gameEpoch || !log.isConnected || busy) return;
      if (page.error || page.revision!==s.revision) {
        more.remove();
        button(log,"↻ "+t[17],()=>gameView(key,section,hero));
        return;
      }
      append(page.entries);
      cursor=page.before;
      if (!cursor) more.remove();
    },"gm-btn gm-older");
    more.setAttribute("aria-label",t[13]+" · "+mini.more);
  }
  function rules() {
    campaignOptions();
    if(s.season_control) {
      const sc=s.season_control;
      const panel=card(body,sc.title+" · "+sc.current);
      panel.classList.add("gm-seasons");
      const options=node(panel,"div","gm-row");
      for(const item of sc.options) button(options,item.label,()=>act("season_set",{value:item.key}));
    }
    for (const group of s.systems) entries(group.title,group.items,(p,x)=>{
      const b=button(p,(x.on?"✓ ":"○ ")+x.label,()=>act("system_toggle",{name:x.name}));
      b.setAttribute("aria-pressed",String(x.on));b.disabled=x.locked;
    });
  }
  function draw(next) {
    section=next; body.replaceChildren();
    buttons.forEach((b,i)=>b.setAttribute("aria-pressed",String(i===next)));
    ({10:scene,11:character,12:world,13:journal,14:rules,crew})[next]();
  }
  draw(section);
  if (check && receipts.get(check.hero)===check && s.revision===check.revision)
    followScene(hero,check);
  else if (s.scene_retry) followScene(hero);
}
