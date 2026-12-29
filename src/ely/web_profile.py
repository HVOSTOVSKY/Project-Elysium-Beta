"""Local profile inventory and memory review for the loopback web chat."""

import json

PAGE_SIZE = 12
DECISIONS = {
    "claims": ("accept", "reject"),
    "candidates": ("accept", "reject"),
    "conflicts": ("choose",),
    "facts": ("forget",),
    "notes": ("close",),
    "known": (),
}


def inventory(registry):
    skills = getattr(registry.plugins.get("skills"), "instance", None)
    fields = ("name", "version", "status", "tools", "failures")
    return {
        "modules": [{k: row[k] for k in fields} for row in registry.status_table()],
        "tools": len(registry.tools),
        "skills": sorted(s.name for s in skills.all()) if skills else [],
    }


def review_page(memory, data, panel=None):
    """Resolve only owner views while holding the same lock as set_unified."""
    with memory.store.db.transaction("web.memory"):
        sources = {}
        if panel is not None and panel.role == "admin":
            scope = panel.owner_scope()
            if scope.startswith("tg:") and panel.shared_destination(scope):
                sources["linked"] = scope
            sources["web"] = "web:local"
        sources["profile"] = "default"
        # Older loopback callers omit the selector and use the terminal profile.
        source = data.get("source", "profile")
        if source == "current":
            source = next(iter(sources))
        if source == "linked" and source not in sources:
            return None
        if not isinstance(source, str) or source not in sources:
            raise ValueError("source")
        page = _review(memory.review(sources[source]), data)
        if page is None:
            return None
        return {**page, "source": source, "sources": list(sources)}


def _review(review, data):
    kind, action = data.get("kind", ""), data.get("action", "")
    offset = data.get("offset", 0)
    if type(offset) is not int or not 0 <= offset < 2**31:
        raise ValueError("offset")
    if kind and kind not in DECISIONS:
        raise ValueError("kind")
    if action:
        key = data["id"]
        if action not in DECISIONS[kind] or type(key) is not int or not 0 < key < 2**63:
            raise ValueError("decision")
        if not review.decide(
            kind, key, data["revision"], keep=action in ("accept", "choose")
        ):
            return None
    counts = review.counts()
    if not kind:
        kind = next((key for key in review.queues if counts[key]), "claims")
    size = PAGE_SIZE
    offset = min(offset, max(0, counts[kind] - 1))
    if kind == "conflicts" and counts[kind]:
        rows = review.conflict(review.items(kind, offset)[0])
        size = len(rows)
        offset = review.conflict_offset(rows[0])
        revision = review.revision(kind, rows)
    else:
        offset -= offset % size
        rows = review.items(kind, offset, size)
    cards = [
        {
            **row,
            "revision": revision
            if kind == "conflicts"
            else review.revision(kind, [row]),
        }
        for row in rows
    ]
    return {
        "kind": kind,
        "counts": counts,
        "rows": cards,
        "actions": DECISIONS[kind],
        "offset": offset,
        "next": offset + size if offset + size < counts[kind] else None,
    }


def panel(ui, memory):
    labels = {
        k: v
        for k, v in ui.items()
        if k.startswith(("profile_", "memory_")) or k == "error"
    }
    return SCRIPT.replace("LABELS", json.dumps(labels).replace("<", r"\u003c")).replace(
        "HAS_MEMORY", json.dumps(bool(memory))
    )


STYLE = """
header{align-items:center;flex-wrap:wrap;gap:.5rem}header small{margin-left:auto}
header button,dialog button{padding:.5rem .8rem;background:#403556;color:#faf2ff;font-size:.9rem}
button:hover,button[aria-pressed=true]{background:#ffd2dc;color:#251029}
dialog{width:min(42rem,96vw);max-height:88dvh;border:1px solid #68547d;border-radius:1.25rem;background:#211b30;color:inherit;padding:0}
dialog::backdrop{background:#0d081bc9}dialog header{position:sticky;top:0;background:#211b30;padding:.9rem 1rem;border-bottom:1px solid #51415e}
dialog header{display:flex;font-weight:600;align-items:center;justify-content:space-between;gap:8px}
dialog button{border:1px solid #524467;border-radius:999px;font:inherit;font-size:.875rem;cursor:pointer}
dialog button:focus-visible{outline:2px solid #c9a7ff;outline-offset:2px}
dialog button:hover,dialog button[aria-pressed=true]{background:#dac3ff;color:#241b33}
dialog .sources{margin:0 0 1rem;gap:5px}
dialog .sources button{background:transparent;border-color:transparent;color:#c8bbd9}
dialog .sources button:is(:hover,[aria-pressed=true]){background:#403356;border-color:#8165aa;color:#f6f2ff}
dialog header button{margin-left:auto}dialog section{padding:1rem}dialog nav{display:flex;gap:.5rem;flex-wrap:wrap}
dialog article,dialog summary{padding:.8rem 0;border-top:1px solid #473b57;overflow-wrap:anywhere}
dialog article small{display:block;white-space:pre-wrap}dialog summary{cursor:pointer;font-weight:bold}
dialog nav,dialog details,dialog article div{margin:.5rem 0}dialog li{overflow-wrap:anywhere}
dialog article button:first-child{background:#d8c3ff;color:#251029}dialog button:disabled{opacity:.6}
"""

SCRIPT = """
{
const labels=LABELS, dialog=document.createElement('dialog');
dialog.setAttribute('aria-labelledby','panel-title');
document.body.append(dialog);
const node=(parent,tag,text)=>{
  const el=document.createElement(tag);el.textContent=text??'';parent.append(el);return el;
};
const button=(parent,label,handler)=>{
  const el=node(parent,'button',label);el.type='button';el.onclick=handler;return el;
};
const title=node(dialog,'header'), heading=node(title,'span');
heading.id='panel-title';
button(title,labels.profile_close,()=>dialog.close());
const body=node(dialog,'section');
let serial=0;
dialog.addEventListener('close',()=>{
  if(dialog.open)return;
  serial++;
  body.replaceChildren();
  body.removeAttribute('aria-busy');
});
async function openPanel(view,data={},stale=false){
  const request=++serial, memory=view==='memory';
  heading.textContent=memory?labels.profile_memory:labels.profile_title;
  if(!dialog.open)dialog.showModal();
  body.setAttribute('aria-busy','true');
  body.querySelectorAll('button').forEach(b=>b.disabled=true);
  try{
    const r=await fetch('/'+view,{method:'POST',headers:{'Content-Type':'application/json','X-Session':secret},body:JSON.stringify(data)});
    if(request!==serial)return;
    if(r.status===409){
      if(stale)throw Error();
      const source=data.source==='linked'?'current':data.source;
      return openPanel(view,{source,kind:data.kind,offset:data.offset},true);
    }
    if(!r.ok)throw Error();
    const x=(await r.json()).reply;
    if(request!==serial)return;
    body.replaceChildren();
    if(stale)node(body,'p',labels.memory_changed).role='alert';
    if(memory)renderReview(x);else renderProfile(x);
    if(!data.action||stale)dialog.scrollTop=0;
  }catch{
    if(request===serial){body.replaceChildren();node(body,'p',labels.error)}
  }finally{if(request===serial)body.removeAttribute('aria-busy')}
}
function renderProfile(x){
  const groups={loaded:[],disabled:[],failed:[]};
  for(const m of x.modules){
    const state=m.status==='broken'?'failed':m.status;
    groups[state].push(m.name+' · '+m.version+' · '+labels.profile_tools+' '+m.tools);
  }
  node(body,'div',labels.profile_modules+' '+x.modules.length+'   ·   '+labels.profile_tools+' '+x.tools);
  for(const [key,values] of Object.entries({failed:groups.failed,loaded:groups.loaded,disabled:groups.disabled,skills:x.skills})){
    if(!values.length)continue;
    const block=node(body,'details');block.open=key==='failed';
    node(block,'summary',labels['profile_'+key]+' · '+values.length);
    const list=node(block,'ul');values.forEach(value=>node(list,'li',value));
  }
}
function renderReview(x){
  const {kind,offset,source}=x;
  const review=data=>openPanel('memory',{source,...data});
  if(x.sources.length>1){
    const sources=node(body,'nav');
    sources.className='sources';
    sources.setAttribute('aria-label',labels.memory_source);
    for(const key of x.sources){
      const pick=button(sources,labels['memory_source_'+key],()=>review({source:key}));
      pick.setAttribute('aria-pressed',key===source);
    }
  }
  const tabs=node(body,'nav');
  tabs.setAttribute('aria-label',labels.profile_memory);
  for(const [key,count] of Object.entries(x.counts)){
    if(!count && key!==kind)continue;
    button(tabs,labels['memory_'+key]+' · '+count,()=>review({kind:key})).setAttribute('aria-pressed',key===kind);
  }
  const text={accept:labels.memory_yes,reject:labels.memory_no,choose:labels.memory_select,forget:labels.memory_remove,close:labels.memory_close};
  if(!x.rows.length)node(body,'p',labels.memory_empty);
  for(const row of x.rows){
    const card=node(body,'article');
    if(row.entity)node(card,'small',row.entity+' · '+row.slot);
    node(card,'div',row.value);
    if(row.quote)node(card,'small',row.quote);
    const actions=node(card,'nav');
    for(const action of x.actions)button(actions,text[action],()=>{
      if((action==='forget'||action==='close')&&!confirm((action==='forget'?labels.memory_delete:labels.memory_close)+'\\n'+row.value))return;
      review({kind,offset,action,id:row.id,revision:row.revision});
    });
  }
  const pages=node(body,'nav');
  if(offset)button(pages,labels.memory_prev,()=>review({kind,offset:offset-1}));
  if(x.next!==null)button(pages,labels.memory_next,()=>review({kind,offset:x.next}));
}
button(q('header'),labels.profile_title,()=>openPanel('profile'));
if(HAS_MEMORY)button(q('header'),labels.profile_memory,()=>openPanel('memory',{source:'current'}));
}
"""
