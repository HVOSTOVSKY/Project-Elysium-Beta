"""The entry screen must paint even while the Telegram SDK is pending."""
from pathlib import Path


def test_opening_and_retry_use_one_accessible_mark():
    folder = Path(__file__).resolve().parents[1] / "modules/communications/miniapp/static"
    html, css, js = [(folder / filename).read_text(encoding="utf8")
                     for filename in ("index.html", "app.css", "app.js")]
    assert html.count('id="asphodel"') == 1
    assert html.index('class="gate opening"') < html.index("telegram-web-app.js")
    assert 'class="bloom" href="#asphodel"' in html and 'class="orbit"' in html
    assert 'role="status" aria-label=' in html
    assert "prefers-reduced-motion: reduce" in css
    assert ".opening .orbit" in css and ".opening .bloom" in css
    assert 'setAttribute("aria-label", mini.opening)' in js
    assert "main.replaceChildren(openingGate)" in js
    assert "${esc(mini.opening)}" not in js


def test_stalled_home_and_manual_retry():
    import shutil
    import subprocess

    import pytest

    if not shutil.which("node"):
        pytest.skip("Node.js is required for the Mini App request test")
    path = Path(__file__).resolve().parents[1] / "modules/communications/miniapp/static/app.js"
    js = path.read_text(encoding="utf8")
    routine = js[js.index("async function api("):js.index('document.addEventListener("keydown"')]
    routine += js[js.index("const openingGate ="):js.index("\nboot();")]
    harness = r"""
const assert = require('node:assert/strict');
const init = 'test', esc = String, S = {tab:'home'};
const mini = {opening:'Eliza',network:'offline',denied:'denied',disconnected:'disconnected',reconnect:'Retry'};
let focused = 0, loaded = 0, painted = 0, busy = 'false', timer, requests = [], delay;
const main = {
    firstElementChild:null, setAttribute:(_,v)=>{busy=v;}, getAttribute:()=>busy,
    replaceChildren:el=>{main.firstElementChild=el;}, querySelector:()=>({focus(){ focused++; }})
};
const opening={setAttribute(){}}, status={}, $=id=>({'#main':main,'#status':status,'#main .opening':opening,'.mark':{outerHTML:''}}[id]);
const go=tab=>{assert.equal(tab,'home'); loaded++;}, setStatus=()=>{painted++;};
const setTimeout = (fn,ms)=>{timer=fn; delay=ms; return 1;}, clearTimeout=()=>{timer=null;};
let mode;
const fetch = async (url,options)=>{
    requests.push({url,options});
    if(mode === 'hang') return new Promise(()=>{});
    if(mode === 'body') return {ok:true,json:()=>new Promise(()=>{})};
    if(mode === 'denied') return {ok:false,status:403,json:async()=>({error:'login'})};
    return {ok:true,json:async()=>({eliza:{name:'Eliza'}})};
};
"""
    checks = r"""
process.exitCode=1;
(async()=>{
    for(const problem of ['hang','body']) {
        mode=problem;
        const count=requests.length;
        const attempt=connectHome();
        await connectHome();
        await new Promise(resolve=>setImmediate(resolve));
        assert.equal(busy,'true');
        assert.equal(requests.length,count+1);
        assert.ok(timer && delay >= 5000 && delay <= 20000);
        timer();
        await attempt;
        assert.equal(requests.at(-1).options.signal.aborted,true);
        assert.equal(status.textContent,'disconnected');
        assert.match(main.innerHTML,/Retry/);
        assert.equal(busy,'false');
        assert.equal(timer,null);
    }
    assert.equal(focused,2);
    mode='denied';
    await connectHome();
    assert.equal(status.textContent,'denied');
    assert.doesNotMatch(main.innerHTML,/Retry/);
    assert.equal(loaded,0);
    mode='ok';
    await connectHome();
    assert.equal(loaded,1);
    assert.equal(painted,1);
    assert.equal(timer,null);
    assert.equal(busy,'false');
    await api('game_action',{}, {action:'say'});
    assert.equal(requests.at(-1).options.signal,undefined);
    process.exitCode=0;
    assert.equal(timer,null);
})().catch(e=>{console.error(e);process.exitCode=1;});
"""
    subprocess.run(["node", "-"], input=harness + routine + checks, text=True, check=True, timeout=10)
