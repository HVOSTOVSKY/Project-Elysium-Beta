/* GameSmith cheat menu for RPG Maker MV and MZ. F10 opens the two-pane category browser. */
(function () {
  'use strict';
  if (window.__GAMESMITH__) return;

  const S = {
    open: false, idx: null, section: 'party', query: '',
    frozenSw: new Map(), frozenVar: new Map(), snapshot: null,
    speed: 1, noEnc: false, noClip: false, godMode: false, oneHit: false,
    flagFilter: 'used', actorId: null,
    eliza: { q: '', answer: '', busy: false, queued: false },
  };
  window.__GAMESMITH__ = S;
  const CM = window.__GS_COMPAT__ || {};

  const LS = 'gamesmith.state';
  const save = () => {
    try {
      localStorage.setItem(LS, JSON.stringify({
        sw: [...S.frozenSw], va: [...S.frozenVar], speed: S.speed,
        noEnc: S.noEnc, noClip: S.noClip, godMode: S.godMode, oneHit: S.oneHit,
      }));
    } catch (e) { /* Empty */ }
  };
  const load = () => {
    try {
      const d = JSON.parse(localStorage.getItem(LS) || '{}');
      if (d.sw) S.frozenSw = new Map(d.sw);
      if (d.va) S.frozenVar = new Map(d.va);
      Object.assign(S, {
        speed: d.speed || 1, noEnc: !!d.noEnc, noClip: !!d.noClip,
        godMode: !!d.godMode, oneHit: !!d.oneHit,
      });
    } catch (e) { /* Empty */ }
  };

  const inGame = () => !!(window.$gameSwitches && window.$gameVariables && window.$gameParty);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));


  async function loadIndex() {
    try {
      const r = await fetch('gamesmith.index.json', { cache: 'no-store' });
      if (r.ok) { S.idx = await r.json(); return; }
    } catch (e) { /* Use the fallback below. */ }
    S.idx = runtimeIndex();
    S.idx.degraded = true;
  }

  function runtimeIndex() {
    const sys = window.$dataSystem || {};
    const pick = (arr, k) => (arr || []).filter(Boolean).map((e) => ({
      id: e.id, k, n: e.name || '', d: (e.description || '').slice(0, 200),
      ic: e.iconIndex || 0, pr: e.price || 0,
    }));
    return {
      engine: (window.Utils && Utils.RPGMAKER_NAME === 'MZ') ? 'MZ' : 'MV',
      title: sys.gameTitle || '',
      switches: (sys.switches || []).map((n, i) => ({ id: i, k: 's', n: n || '', w: 0, r: 0, s: 0, ctx: '', score: 0 })).slice(1),
      variables: (sys.variables || []).map((n, i) => ({ id: i, k: 'v', n: n || '', w: 0, r: 0, s: 0, ctx: '', score: 0, cmp: [] })).slice(1),
      items: [...pick(window.$dataItems, 'i'), ...pick(window.$dataWeapons, 'w'), ...pick(window.$dataArmors, 'a')],
      skills: pick(window.$dataSkills, 'k'),
      actors: (window.$dataActors || []).filter(Boolean).map((a) => ({ id: a.id, n: a.name, nick: a.nickname || '' })),
      maps: (window.$dataMapInfos || []).map((m, i) => (m ? { id: i, n: m.name || ('карта ' + i), p: m.parentId || 0 } : null)).filter(Boolean),
      hotspots: [], terms: { params: (sys.terms || {}).params || [] },
      actions: [],
    };
  }

  const PARAM_NAMES = ['Макс. HP', 'Макс. MP', 'Атака', 'Защита', 'Маг. атака',
    'Маг. защита', 'Ловкость', 'Удача'];
  const paramName = (i) => {
    const t = S.idx && S.idx.terms && S.idx.terms.params;
    return (t && t[i]) || PARAM_NAMES[i] || ('параметр ' + i);
  };


  const itemDb = (k) => (k === 'i' ? window.$dataItems : k === 'w' ? window.$dataWeapons : window.$dataArmors);

  const OPS = {
    sw: (id) => $gameSwitches.value(id),
    setSw(id, v) { $gameSwitches.setValue(id, v); },
    va: (id) => $gameVariables.value(id),
    setVa(id, v) { $gameVariables.setValue(id, v); },
    freezeSw(id) {
      S.frozenSw.has(id) ? S.frozenSw.delete(id) : S.frozenSw.set(id, OPS.sw(id));
      save();
    },
    freezeVa(id) {
      S.frozenVar.has(id) ? S.frozenVar.delete(id) : S.frozenVar.set(id, OPS.va(id));
      save();
    },
    count: (k, id) => { const o = (itemDb(k) || [])[id]; return o ? $gameParty.numItems(o) : 0; },
    setItem(k, id, n) {
      const o = (itemDb(k) || [])[id];
      if (!o) return;
      $gameParty.gainItem(o, Math.max(0, n) - $gameParty.numItems(o), true);
    },
    gold: () => $gameParty.gold(),
    setGold(n) { $gameParty.gainGold(n - $gameParty.gold()); },
    members: () => (window.$gameParty ? $gameParty.allMembers() : []),
    actor: (id) => (window.$gameActors ? $gameActors.actor(id) : null),
    healAll() { OPS.members().forEach((a) => a.recoverAll()); },
    levelTo(a, lv) { a.changeLevel(Math.max(1, Math.min(lv, a.maxLevel())), false); },
    addParam(a, i, delta) {
      a.addParam(i, delta);
      if (i === 0) a.setHp(a.mhp);
      if (i === 1) a.setMp(a.mmp);
    },
    learnAll(a) {
      const cls = $dataClasses[a._classId];
      (cls && cls.learnings || []).forEach((l) => a.learnSkill(l.skillId));
    },
    teleport(mapId, x, y) {
      $gamePlayer.reserveTransfer(mapId, x || 0, y || 0, 2, 0);
      S.open = false;
      render();
    },
  };


  function installHooks() {
    const swSet = Game_Switches.prototype.setValue;
    Game_Switches.prototype.setValue = function (id, v) {
      if (S.frozenSw.has(id) && !S.__own) v = S.frozenSw.get(id);
      swSet.call(this, id, v);
    };
    const vaSet = Game_Variables.prototype.setValue;
    Game_Variables.prototype.setValue = function (id, v) {
      if (S.frozenVar.has(id) && !S.__own) v = S.frozenVar.get(id);
      vaSet.call(this, id, v);
    };
    const enc = Game_Player.prototype.executeEncounter;
    Game_Player.prototype.executeEncounter = function () {
      return S.noEnc ? false : enc.call(this);
    };
    const canPass = Game_CharacterBase.prototype.canPass;
    Game_CharacterBase.prototype.canPass = function (x, y, d) {
      return (S.noClip && this === $gamePlayer) ? true : canPass.call(this, x, y, d);
    };
    const speed = Game_Player.prototype.realMoveSpeed;
    Game_Player.prototype.realMoveSpeed = function () {
      return speed.call(this) + (S.speed > 1 ? Math.log2(S.speed) * 2 : 0);
    };
    const dmg = Game_Action.prototype.executeDamage;
    Game_Action.prototype.executeDamage = function (target, value) {
      if (S.godMode && target.isActor && target.isActor()) value = Math.min(0, value);
      if (S.oneHit && target.isEnemy && target.isEnemy() && value > 0) value = target.hp;
      dmg.call(this, target, value);
    };
  }

  function tick() {
    if (inGame()) {
      S.__own = true;
      try {
        S.frozenSw.forEach((v, id) => { if ($gameSwitches.value(id) !== v) $gameSwitches.setValue(id, v); });
        S.frozenVar.forEach((v, id) => { if ($gameVariables.value(id) !== v) $gameVariables.setValue(id, v); });
      } catch (e) { /* The active scene can be absent during transitions. */ }
      S.__own = false;
    }
    setTimeout(tick, 300);
  }


  const swCount = () => (($dataSystem && $dataSystem.switches) || []).length;
  const vaCount = () => (($dataSystem && $dataSystem.variables) || []).length;

  function takeSnapshot() {
    if (!inGame()) return;
    const sw = {}, va = {};
    for (let i = 1; i < swCount(); i++) sw[i] = OPS.sw(i);
    for (let i = 1; i < vaCount(); i++) va[i] = OPS.va(i);
    S.snapshot = { sw, va, at: Date.now() };
  }

  function diffRows() {
    if (!S.snapshot || !inGame()) return [];
    const mSw = new Map(S.idx.switches.map((e) => [e.id, e]));
    const mVa = new Map(S.idx.variables.map((e) => [e.id, e]));
    const out = [];
    for (let i = 1; i < swCount(); i++) {
      const now = OPS.sw(i), was = S.snapshot.sw[i];
      if (now === was) continue;
      out.push({ ...(mSw.get(i) || { id: i, k: 's', n: '', w: 0, r: 0, s: 0, ctx: '', score: 0 }),
        _was: was ? 'ON' : 'OFF', _now: now ? 'ON' : 'OFF' });
    }
    for (let i = 1; i < vaCount(); i++) {
      const now = OPS.va(i), was = S.snapshot.va[i];
      if (now === was) continue;
      out.push({ ...(mVa.get(i) || { id: i, k: 'v', n: '', w: 0, r: 0, s: 0, ctx: '', score: 0, cmp: [] }),
        _was: String(was), _now: String(now) });
    }
    return out.sort((a, b) => b.score - a.score);
  }


  function searchAll(q, pool) {
    const terms = q.toLowerCase().split(/\s+/).filter(Boolean);
    const num = /^#?(\d+)$/.exec(q.trim());
    if (!terms.length) {
      return pool.filter((e) => (e.score || 0) > 0)
        .sort((a, b) => (b.score || 0) - (a.score || 0)).slice(0, 200);
    }
    const scored = [];
    for (const e of pool) {
      let hit = 0;
      const name = (e.n || '').toLowerCase();
      const ctx = (e.ctx || e.d || '').toLowerCase();
      if (num && e.id === +num[1]) hit += 500;
      for (const t of terms) {
        if (name.includes(t)) hit += name.startsWith(t) ? 120 : 60;
        else if (ctx.includes(t)) hit += 25;
        else { hit = -1; break; }
      }
      if (hit > 0) scored.push([hit + Math.min(e.score || 0, 200) / 10, e]);
    }
    return scored.sort((a, b) => b[0] - a[0]).slice(0, 200).map((p) => p[1]);
  }

  const allPool = () => {
    const i = S.idx;
    return [...i.switches, ...i.variables, ...i.items,
      ...i.actors.map((a) => ({ ...a, k: 'act' })),
      ...i.maps.map((m) => ({ ...m, k: 'map' }))];
  };


  const __GS_CSS__ = `
#gs-root{position:fixed;inset:0;z-index:2147483600;display:none;
  font:13px/1.45 system-ui,"Segoe UI",sans-serif;color:#e6e8ee}
#gs-root.on{display:block}
#gs-back{position:absolute;inset:0;background:rgba(5,6,9,.55);backdrop-filter:blur(3px)}
#gs-win{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);
  width:min(1000px,95vw);height:min(680px,92vh);
  background:rgba(9,11,16,.62);backdrop-filter:blur(22px) saturate(1.25);
  border:1px solid rgba(120,140,190,.24);border-radius:16px;
  box-shadow:0 30px 90px rgba(0,0,0,.6), inset 0 1px 0 rgba(255,255,255,.05);
  display:grid;grid-template-columns:200px 1fr;grid-template-rows:auto 1fr auto;
  grid-template-areas:"head head" "nav body" "foot foot";overflow:hidden;isolation:isolate}
#gs-iso{position:absolute;inset:-60px;z-index:-1;opacity:.55;pointer-events:none;
  background-size:cover;animation:gsdrift 70s ease-in-out infinite alternate}
@keyframes gsdrift{from{transform:translate(0,0) scale(1.04)}to{transform:translate(-40px,-26px) scale(1.08)}}
#gs-head{grid-area:head;display:flex;align-items:center;gap:12px;padding:13px 18px;
  border-bottom:1px solid rgba(120,140,190,.14)}
#gs-head b{font-size:16px;letter-spacing:.2px}
#gs-head .sub{color:#8d94a6;font-size:11px;flex:1}
#gs-head .sub{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#gs-q{width:min(300px,35vw);background:rgba(10,12,18,.8);border:1px solid rgba(60,72,98,.7);
  border-radius:9px;color:#e6e8ee;padding:8px 12px;outline:none;font:inherit}
#gs-q:focus{border-color:#4d7cff}
#gs-nav{grid-area:nav;padding:12px 10px;overflow:auto;background:rgba(6,8,12,.35);
  border-right:1px solid rgba(120,140,190,.12)}
#gs-nav button{display:block;width:100%;text-align:left;background:none;border:none;
  color:#8d94a6;padding:9px 12px;border-radius:9px;cursor:pointer;font:inherit;margin-bottom:2px}
#gs-nav button:hover{background:rgba(255,255,255,.05);color:#e6e8ee}
#gs-nav button.on{background:rgba(59,108,240,.32);color:#fff;font-weight:600}
#gs-nav .grp{color:#5d6680;font-size:10px;text-transform:uppercase;letter-spacing:.8px;
  padding:14px 12px 5px}
#gs-body{grid-area:body;overflow:auto;padding:16px 18px}
#gs-body::-webkit-scrollbar{width:9px}
#gs-body::-webkit-scrollbar-thumb{background:rgba(120,135,170,.35);border-radius:5px}
#gs-foot{grid-area:foot;border-top:1px solid rgba(120,140,190,.12);padding:8px 18px;
  color:#6f7891;font-size:11px;display:flex;justify-content:space-between}
h3.gs-h{margin:0 0 4px;font-size:18px;font-weight:600}
p.gs-sub{margin:0 0 14px;color:#8d94a6;font-size:12px}
.gs-card{background:rgba(28,34,48,.55);border:1px solid rgba(90,108,150,.28);
  border-radius:12px;padding:13px 15px;margin-bottom:10px}
.gs-card h4{margin:0 0 9px;font-size:11px;color:#8d94a6;font-weight:600;
  text-transform:uppercase;letter-spacing:.6px}
.gs-line{display:flex;align-items:center;gap:8px;padding:5px 0}
.gs-line .lbl{flex:1;color:#cdd3e0}
.gs-line .val{color:#8d94a6;font-variant-numeric:tabular-nums;min-width:62px;text-align:right}
button.gs-b,.gs-chip{background:rgba(35,42,56,.9);border:1px solid rgba(64,76,102,.8);
  color:#dde2ee;border-radius:9px;padding:5px 11px;cursor:pointer;font:inherit;font-size:12px}
button.gs-b:hover,.gs-chip:hover{background:rgba(48,58,78,.95);border-color:#4d7cff}
#gs-win :focus-visible{outline:2px solid #c9a7ff;outline-offset:2px}
button.gs-b[disabled]{opacity:.45;cursor:default}
button.gs-b.on{background:#3b6cf0;border-color:#3b6cf0;color:#fff}
button.gs-b.lock{background:rgba(38,110,82,.9);border-color:rgba(38,110,82,.9);color:#e9fff6}
input.gs-i{width:96px;background:rgba(10,12,18,.85);border:1px solid rgba(60,72,98,.7);
  color:#e6e8ee;border-radius:8px;padding:5px 8px;font:inherit}
.gs-row{display:grid;grid-template-columns:52px 1fr auto;gap:10px;align-items:start;
  padding:9px 8px;border-radius:10px;border-bottom:1px solid rgba(120,140,190,.08)}
.gs-row:hover{background:rgba(255,255,255,.04)}
.gs-tag{font-size:10px;text-transform:uppercase;letter-spacing:.4px;color:#0b0d12;
  border-radius:6px;padding:2px 4px;text-align:center;font-weight:700}
.gs-tag.s{background:#6f95ff}.gs-tag.v{background:#5fd39b}.gs-tag.i{background:#e8b355}
.gs-tag.w{background:#e07a5f}.gs-tag.a{background:#a78bfa}.gs-tag.map{background:#5cc0e0}
.gs-tag.act{background:#e57aa9}
.gs-nm{font-weight:600}.gs-nm .dim{color:#6f7891;font-weight:400}
.gs-meta{color:#8d94a6;font-size:11.5px;margin-top:2px}
.gs-ctx{color:#7d86a0;font-size:11.5px;margin-top:3px;font-style:italic;
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.gs-act{display:flex;gap:5px;flex-wrap:wrap;justify-content:flex-end;max-width:360px}
.gs-empty{color:#6f7891;padding:30px 10px;text-align:center}
.gs-filters{display:flex;gap:6px;margin-bottom:10px}
#gs-toast{position:absolute;left:50%;bottom:44px;transform:translateX(-50%);
  background:rgba(20,24,34,.95);border:1px solid rgba(90,108,150,.4);border-radius:10px;
  padding:8px 15px;color:#e6e8ee;opacity:0;transition:opacity .2s;pointer-events:none}
#gs-toast.on{opacity:1}
@media(max-width:650px){
  #gs-win{grid-template-columns:128px 1fr}
  #gs-head,#gs-body,#gs-foot{padding-left:11px;padding-right:11px}
  #gs-nav{padding:7px 5px}
  #gs-nav button{padding:7px}
  .gs-row{grid-template-columns:45px 1fr;gap:6px}
  .gs-row .gs-act{grid-column:2;justify-content:flex-start}
}
@media(prefers-reduced-motion:reduce){#gs-iso{animation:none}}
`;

  function contourImage(w, h) {
    const cv = document.createElement('canvas');
    cv.width = w; cv.height = h;
    const g = cv.getContext('2d');
    const S = 9, cols = Math.ceil(w / S) + 1, rows = Math.ceil(h / S) + 1;
    const blobs = [];
    let seed = 7;
    const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
    for (let i = 0; i < 9; i++) {
      blobs.push([rnd() * 1.2 - 0.1, rnd() * 1.2 - 0.1, 0.13 + rnd() * 0.21, (0.6 + rnd() * 0.8) * (rnd() < 0.5 ? -1 : 1)]);
    }
    const z = new Float32Array(cols * rows);
    let lo = 1e9, hi = -1e9;
    for (let j = 0; j < rows; j++) for (let i = 0; i < cols; i++) {
      const x = i * S / w, y = j * S / h;
      let v = 0.22 * Math.sin(x * 5.1 + 1.3) * Math.cos(y * 3.7 - 0.4) + 0.12 * Math.sin((x + y) * 9);
      for (const b of blobs) v += b[3] * Math.exp(-((x - b[0]) ** 2 + ((y - b[1]) * 1.25) ** 2) / (2 * b[2] * b[2]));
      z[j * cols + i] = v; lo = Math.min(lo, v); hi = Math.max(hi, v);
    }
    const lerp = (a, b, l) => (l - a) / ((b - a) || 1e-9);
    for (let k = 1; k < 26; k++) {
      const lvl = lo + (hi - lo) * k / 26;
      g.strokeStyle = k % 5 ? 'rgba(96,124,186,.30)' : 'rgba(120,154,232,.55)';
      g.lineWidth = k % 5 ? 1 : 1.3;
      g.beginPath();
      for (let j = 0; j < rows - 1; j++) for (let i = 0; i < cols - 1; i++) {
        const a = z[j * cols + i], b = z[j * cols + i + 1], c = z[(j + 1) * cols + i + 1], d = z[(j + 1) * cols + i];
        const pts = [];
        if ((a > lvl) !== (b > lvl)) pts.push([i + lerp(a, b, lvl), j]);
        if ((b > lvl) !== (c > lvl)) pts.push([i + 1, j + lerp(b, c, lvl)]);
        if ((d > lvl) !== (c > lvl)) pts.push([i + lerp(d, c, lvl), j + 1]);
        if ((a > lvl) !== (d > lvl)) pts.push([i, j + lerp(a, d, lvl)]);
        for (let q = 0; q + 1 < pts.length; q += 2) {
          g.moveTo(pts[q][0] * S, pts[q][1] * S);
          g.lineTo(pts[q + 1][0] * S, pts[q + 1][1] * S);
        }
      }
      g.stroke();
    }
    return cv.toDataURL('image/png');
  }

  const CSS = __GS_CSS__;


  const HINTS = {
    "en": {
      "eliza": "Eliza",
      "ask": "Ask Eliza",
      "intro": "Eliza receives the game title, current location, party details and your question. If the model is busy, check panel notifications later.",
      "where": "Where are you stuck?",
      "example": "I can’t open the north door in the temple.",
      "level": "How much help?",
      "subtle": "Hint",
      "next": "Where to look",
      "solve": "Solution",
      "thinking": "Eliza is thinking…",
      "later": "Question saved",
      "missing": "Enter a question first.",
      "game": "Game",
      "map": "Map",
      "leader": "Leader",
      "lvl": "Level",
      "party": "Party size",
      "gold": "Gold",
      "launch": "Open GameSmith from the Elysium panel.",
      "tooLong": "The reply is too long.",
      "timeout": "The request timed out.",
      "empty": "No reply.",
      "failed": "Could not get a hint."
    },
    "ru": {
      "eliza": "Элиза",
      "ask": "Спросить Элизу",
      "intro": "Элиза получит название игры, текущую локацию, сведения об отряде и вопрос. Если модель занята, ответ придёт позже в уведомления панели.",
      "where": "Где застряли?",
      "example": "Не могу открыть северную дверь в храме.",
      "level": "Уровень подсказки",
      "subtle": "Намёк",
      "next": "Где искать",
      "solve": "Решение",
      "thinking": "Элиза думает…",
      "later": "Вопрос сохранён",
      "missing": "Сначала введите вопрос.",
      "game": "Игра",
      "map": "Карта",
      "leader": "Лидер",
      "lvl": "Уровень",
      "party": "В отряде",
      "gold": "Золото",
      "launch": "Откройте GameSmith через панель Элизиума.",
      "tooLong": "Слишком длинный ответ.",
      "timeout": "Время ожидания истекло.",
      "empty": "Нет ответа.",
      "failed": "Не удалось получить подсказку."
    },
    "ja": {
      "eliza": "エリザ",
      "ask": "エリザに聞く",
      "intro": "ゲーム名、現在地、パーティー情報、質問をエリザに送ります。モデルが使用中の場合は、後でパネルの通知をご確認ください。",
      "where": "どこで困っていますか？",
      "example": "神殿の北の扉が開きません。",
      "level": "ヒントの詳しさ",
      "subtle": "ヒント",
      "next": "探す場所",
      "solve": "解き方",
      "thinking": "エリザが考えています…",
      "later": "質問を保存しました",
      "missing": "まず質問を入力してください。",
      "game": "ゲーム",
      "map": "マップ",
      "leader": "リーダー",
      "lvl": "レベル",
      "party": "人数",
      "gold": "所持金",
      "launch": "エリジウムのパネルから GameSmith を開いてください。",
      "tooLong": "回答が長すぎます。",
      "timeout": "応答がタイムアウトしました。",
      "empty": "応答がありません。",
      "failed": "ヒントを取得できませんでした。"
    },
    "zh": {
      "eliza": "伊丽莎",
      "ask": "询问伊丽莎",
      "intro": "伊丽莎将收到游戏名称、当前位置、队伍信息和问题。模型忙碌时，请稍后查看面板通知。",
      "where": "你在哪里遇到了困难？",
      "example": "我打不开神殿北边的门。",
      "level": "提示程度",
      "subtle": "小提示",
      "next": "去哪里找",
      "solve": "解法",
      "thinking": "伊丽莎正在思考…",
      "later": "问题已保存",
      "missing": "请先输入问题。",
      "game": "游戏",
      "map": "地图",
      "leader": "队长",
      "lvl": "等级",
      "party": "队伍人数",
      "gold": "金币",
      "launch": "请从 Elysium 面板打开 GameSmith。",
      "tooLong": "回复过长。",
      "timeout": "请求超时。",
      "empty": "没有回复。",
      "failed": "未能获取提示。"
    }
  };
  const hintLocale = typeof process !== 'undefined' && process.env && process.env.GAMESMITH_HINT_LOCALE;
  const hintText = Object.prototype.hasOwnProperty.call(HINTS, hintLocale) ? HINTS[hintLocale] : HINTS.en;

  const SECTIONS = [
    ['— ' + hintText.eliza, null],
    ['eliza', hintText.ask],
    ['actions', 'Мои действия'],
    ['— Игра', null],
    ['party', 'Отряд'],
    ['items', 'Предметы'],
    ['world', 'Мир и карты'],
    ['battle', 'Бой'],
    ['— Внутренности', null],
    ['flags', 'Флаги и числа'],
    ['watch', 'Что изменилось'],
    ['search', 'Общий поиск'],
    ['— Прочее', null],
    ['system', 'Курсор и состояние'],
  ];

  const TAGN = { s: 'флаг', v: 'число', i: 'предм', w: 'оруж', a: 'броня', map: 'карта', act: 'герой' };

  function metaLine(e) {
    if (e.k === 's' || e.k === 'v') {
      const p = [];
      if (e.r) p.push(`читают ${e.r}`);
      if (e.w) p.push(`пишут ${e.w}`);
      if (e.s) p.push(`в скриптах ${e.s}`);
      if (!p.length) p.push('нигде не встречается');
      if (e.k === 'v' && e.cmp && e.cmp.length) p.push('сравнивают с ' + e.cmp.slice(0, 5).join(', '));
      return p.join(' · ');
    }
    if ('iwa'.includes(e.k)) return e.d || (e.pr ? 'цена ' + e.pr : '');
    if (e.k === 'map') return 'карта №' + e.id;
    return e.nick || '';
  }

  function rowActions(e) {
    if (!inGame()) return '';
    if (e.k === 's') {
      const on = OPS.sw(e.id), lk = S.frozenSw.has(e.id);
      return `<button class="gs-b ${on ? 'on' : ''}" data-a="sw" data-id="${e.id}">${on ? 'ON' : 'OFF'}</button>
        <button class="gs-b ${lk ? 'lock' : ''}" data-a="swlock" data-id="${e.id}" title="держать значение">замок</button>`;
    }
    if (e.k === 'v') {
      const cur = OPS.va(e.id), lk = S.frozenVar.has(e.id);
      const nums = [...new Set((e.cmp || []).map((c) => parseInt(c.split(' ')[1], 10))
        .filter(Number.isFinite))].slice(0, 4);
      const chips = nums.map((n) => `<button class="gs-chip" data-a="vaset" data-id="${e.id}" data-v="${n}">${n}</button>`).join('');
      return `${chips}<input class="gs-i" data-a="vainput" data-id="${e.id}" value="${esc(cur)}">
        <button class="gs-b ${lk ? 'lock' : ''}" data-a="valock" data-id="${e.id}">замок</button>`;
    }
    if ('iwa'.includes(e.k)) {
      const n = OPS.count(e.k, e.id);
      return `<span class="gs-meta">есть ${n}</span>
        <button class="gs-b" data-a="item" data-k="${e.k}" data-id="${e.id}" data-v="1">+1</button>
        <button class="gs-b" data-a="item" data-k="${e.k}" data-id="${e.id}" data-v="10">+10</button>
        <button class="gs-b" data-a="itemset" data-k="${e.k}" data-id="${e.id}" data-v="99">99</button>
        <button class="gs-b" data-a="itemset" data-k="${e.k}" data-id="${e.id}" data-v="0">×</button>`;
    }
    if (e.k === 'map') {
      const hs = (S.idx.hotspots || []).filter((h) => h.map === e.id).slice(0, 2);
      return hs.map((h) => `<button class="gs-b" data-a="tp" data-id="${e.id}" data-x="${h.x}" data-y="${h.y}">→ ${h.x},${h.y}</button>`).join('')
        + `<button class="gs-b" data-a="tp" data-id="${e.id}" data-x="0" data-y="0">перейти</button>`;
    }
    if (e.k === 'act') return `<button class="gs-b" data-a="actor" data-id="${e.id}">открыть</button>`;
    return '';
  }

  function row(e) {
    const diff = e._now !== undefined ? ` <span class="dim">${esc(e._was)} → ${esc(e._now)}</span>` : '';
    return `<div class="gs-row"><span class="gs-tag ${e.k}">${TAGN[e.k] || e.k}</span>
      <div><div class="gs-nm">${esc(e.n) || '<span class="dim">без имени</span>'}
        <span class="dim">#${e.id}</span>${diff}</div>
        <div class="gs-meta">${esc(metaLine(e))}</div>
        ${e.ctx ? `<div class="gs-ctx">«${esc(e.ctx)}»</div>` : ''}</div>
      <div class="gs-act">${rowActions(e)}</div></div>`;
  }


  const need = '<div class="gs-empty">Загрузи сохранение или начни новую игру —<br>пока игра не идёт, менять нечего.</div>';
  const tgl = (k, label) => `<button class="gs-b ${S[k] ? 'on' : ''}" data-a="tgl" data-k="${k}">${label}</button>`;

  function secParty() {
    if (!inGame()) return need;
    const ms = OPS.members();
    const cur = ms.find((a) => a.actorId() === S.actorId) || ms[0];
    let h = `<h3 class="gs-h">Отряд</h3><p class="gs-sub">Здоровье, уровни, параметры и навыки героев.</p>
      <div class="gs-card"><h4>Весь отряд разом</h4><div class="gs-act" style="justify-content:flex-start">
        <button class="gs-b" data-a="healall">восстановить всех</button>
        <button class="gs-b" data-a="lvlall" data-v="10">+10 уровней всем</button>
        ${tgl('godMode', 'неуязвимость')}
      </div></div>`;
    if (!ms.length) return h + '<div class="gs-empty">В отряде никого нет.</div>';

    h += '<div class="gs-card"><h4>Кто</h4><div class="gs-act" style="justify-content:flex-start">'
      + ms.map((a) => `<button class="gs-b ${a === cur ? 'on' : ''}" data-a="pick" data-id="${a.actorId()}">${esc(a.name())}</button>`).join('')
      + '</div></div>';

    h += `<div class="gs-card"><h4>${esc(cur.name())} — уровень ${cur.level}</h4>
      <div class="gs-line"><span class="lbl">Здоровье</span><span class="val">${cur.hp} / ${cur.mhp}</span>
        <button class="gs-b" data-a="full" data-id="${cur.actorId()}">восстановить</button></div>
      <div class="gs-line"><span class="lbl">Уровень</span><span class="val">${cur.level}</span>
        <button class="gs-b" data-a="lvl" data-id="${cur.actorId()}" data-v="1">+1</button>
        <button class="gs-b" data-a="lvl" data-id="${cur.actorId()}" data-v="10">+10</button>
        <button class="gs-b" data-a="lvlmax" data-id="${cur.actorId()}">максимум</button></div>
      <div class="gs-line"><span class="lbl">Навыки</span><span class="val"></span>
        <button class="gs-b" data-a="skills" data-id="${cur.actorId()}">выучить все по классу</button></div>
    </div>`;

    h += '<div class="gs-card"><h4>Параметры</h4>';
    for (let i = 0; i < 8; i++) {
      h += `<div class="gs-line"><span class="lbl">${esc(paramName(i))}</span>
        <span class="val">${cur.param(i)}</span>
        <button class="gs-b" data-a="par" data-id="${cur.actorId()}" data-i="${i}" data-v="100">+100</button>
        <button class="gs-b" data-a="par" data-id="${cur.actorId()}" data-i="${i}" data-v="1000">+1000</button>
        <button class="gs-b" data-a="parr" data-id="${cur.actorId()}" data-i="${i}">сброс</button></div>`;
    }
    return h + '</div>';
  }


  function secItems() {
    if (!inGame()) return need;
    const pool = S.idx.items;
    const list = S.query ? searchAll(S.query, pool) : pool.slice(0, 200);
    return `<h3 class="gs-h">Предметы</h3>
      <p class="gs-sub">Ищи по названию или описанию в поле сверху. Всего в игре: ${pool.length}.</p>
      <div class="gs-card"><h4>Золото — ${OPS.gold()}</h4>
        <div class="gs-act" style="justify-content:flex-start">
          <button class="gs-b" data-a="gold" data-v="10000">+10 000</button>
          <button class="gs-b" data-a="gold" data-v="1000000">+1 000 000</button>
          <input class="gs-i" data-a="goldinput" value="${OPS.gold()}">
        </div></div>
      ${list.length ? list.map(row).join('') : '<div class="gs-empty">Ничего не найдено.</div>'}`;
  }

  function secWorld() {
    if (!inGame()) return need;
    const maps = S.query ? searchAll(S.query, S.idx.maps.map((m) => ({ ...m, k: 'map' })))
      : S.idx.maps.map((m) => ({ ...m, k: 'map' }));
    const hot = (S.idx.hotspots || []).slice(0, 8);
    let h = `<h3 class="gs-h">Мир и карты</h3>
      <p class="gs-sub">Передвижение и переходы. Всего карт: ${S.idx.maps.length}.</p>
      <div class="gs-card"><h4>Передвижение</h4><div class="gs-act" style="justify-content:flex-start">
        ${tgl('noEnc', 'без случайных боёв')}
        ${tgl('noClip', 'ходить сквозь стены')}
        ${[1, 2, 4, 8].map((n) => `<button class="gs-b ${S.speed === n ? 'on' : ''}" data-a="speed" data-v="${n}">скорость ×${n}</button>`).join('')}
      </div></div>`;
    if (hot.length) {
      h += '<div class="gs-card"><h4>Куда игра водит чаще всего</h4>'
        + hot.map((x) => `<div class="gs-line"><span class="lbl">${esc(x.name)}</span>
            <span class="val">${x.n} переходов</span>
            <button class="gs-b" data-a="tp" data-id="${x.map}" data-x="${x.x}" data-y="${x.y}">перейти</button></div>`).join('')
        + '</div>';
    }
    return h + (maps.length ? maps.slice(0, 200).map(row).join('')
      : '<div class="gs-empty">Карт не нашлось.</div>');
  }

  function secBattle() {
    if (!inGame()) return need;
    const fight = window.$gameParty && $gameParty.inBattle();
    return `<h3 class="gs-h">Бой</h3>
      <p class="gs-sub">${fight ? 'Бой идёт — кнопки сработают сразу.' : 'Сейчас боя нет, переключатели запомнятся на будущее.'}</p>
      <div class="gs-card"><h4>Постоянно</h4><div class="gs-act" style="justify-content:flex-start">
        ${tgl('godMode', 'неуязвимость отряда')}
        ${tgl('oneHit', 'убивать врагов с одного удара')}
        ${tgl('noEnc', 'без случайных боёв')}
      </div></div>
      <div class="gs-card"><h4>Текущий бой</h4><div class="gs-act" style="justify-content:flex-start">
        <button class="gs-b" data-a="win" ${fight ? '' : 'disabled'}>победа</button>
        <button class="gs-b" data-a="esc" ${fight ? '' : 'disabled'}>прервать бой</button>
        <button class="gs-b" data-a="healall">восстановить отряд</button>
      </div></div>`;
  }

  function secActions() {
    if (!inGame()) return need;
    const actions = (S.idx && S.idx.actions) || [];
    if (!actions.length) return '<h3 class="gs-h">Мои действия</h3>'
      + '<div class="gs-empty">Элиза ещё не подготовила действий для этой игры.</div>';
    return '<h3 class="gs-h">Мои действия</h3><p class="gs-sub">Кнопки подготовлены до запуска игры.</p>'
      + actions.map((x) => `<div class="gs-card"><h4>${esc(x.label)}</h4>`
        + `<div class="gs-meta">${esc(x.target_name || '')}</div>`
        + `<button class="gs-b" data-a="custom" data-id="${esc(x.id)}">Применить</button></div>`).join('');
  }


  const FILTERS = [
    ['used', 'нужные'],
    ['named', 'с именем'],
    ['nameless', 'без имени, но со смыслом'],
    ['all', 'все подряд'],
  ];

  function secFlags() {
    if (!inGame()) return need;
    let pool = [...S.idx.switches, ...S.idx.variables];
    if (S.flagFilter === 'used') pool = pool.filter((e) => (e.score || 0) >= 6);
    else if (S.flagFilter === 'named') pool = pool.filter((e) => (e.n || '').trim());
    else if (S.flagFilter === 'nameless') pool = pool.filter((e) => !(e.n || '').trim() && e.ctx);
    const list = searchAll(S.query, pool);
    return `<h3 class="gs-h">Флаги и числа</h3>
      <p class="gs-sub">Сверху то, на чём завязано больше всего логики. Замок держит значение,
        даже если игра пытается его изменить.</p>
      <div class="gs-filters">${FILTERS.map(([k, l]) =>
        `<button class="gs-b ${S.flagFilter === k ? 'on' : ''}" data-a="filter" data-k="${k}">${l}</button>`).join('')}</div>
      ${list.length ? list.map(row).join('') : `<div class="gs-empty">${S.flagFilter === 'used' && !S.query
        ? 'Флагов, на которых держится много логики, не нашлось.<br>Загляни в «с именем» или «все подряд».'
        : 'Ничего не найдено.'}</div>`}`;
  }

  function secWatch() {
    if (!inGame()) return need;
    const rows = S.snapshot ? diffRows() : [];
    return `<h3 class="gs-h">Что изменилось</h3>
      <p class="gs-sub">Самый быстрый способ найти нужный флаг, когда не знаешь его имени:
        сними слепок, поиграй минуту, вернись сюда.</p>
      <div class="gs-card"><div class="gs-act" style="justify-content:flex-start">
        <button class="gs-b" data-a="snap">снять слепок</button>
        <span class="gs-meta">${S.snapshot
          ? 'слепок от ' + new Date(S.snapshot.at).toLocaleTimeString() + ', охвачено '
            + (swCount() - 1) + ' флагов и ' + (vaCount() - 1) + ' чисел'
          : 'слепок ещё не снят'}</span>
      </div></div>
      ${!S.snapshot ? '' : (rows.length
        ? `<p class="gs-sub">Изменилось записей: ${rows.length}</p>` + rows.map(row).join('')
        : '<div class="gs-empty">С момента слепка ничего не поменялось.</div>')}`;
  }

  function secSearch() {
    if (!inGame() && !S.idx) return need;
    const list = searchAll(S.query, allPool());
    return `<h3 class="gs-h">Общий поиск</h3>
      <p class="gs-sub">Ищет сразу по всему: флаги, числа, предметы, герои, карты.
        Можно вводить номер, например #42.</p>
      ${list.length ? list.map(row).join('')
        : '<div class="gs-empty">Введи запрос в поле сверху.</div>'}`;
  }


  function secSystem() {
    const cur = (CM.cursor && CM.cursor.state) || { mode: 'off', dx: 0, dy: 0 };
    const rep = CM.report ? CM.report() : null;
    const cf = rep && rep['починка регистра'];
    let h = `<h3 class="gs-h">Курсор и состояние</h3>
      <p class="gs-sub">Если мышь попадает мимо того, что видно, дело в стыке игры
        с рабочим столом. Изнутри игры это не измерить, зато можно обойти.</p>
      <div class="gs-card"><h4>Прицел мыши</h4>
        <div class="gs-line"><span class="lbl">Свой курсор вместо системного</span>
          <span class="val"></span>
          <button class="gs-b ${cur.mode === 'draw' ? 'on' : ''}" data-a="cur" data-v="draw">включить</button>
          <button class="gs-b ${cur.mode !== 'draw' ? 'on' : ''}" data-a="cur" data-v="off">выключить</button></div>
        <div class="gs-meta" style="margin:2px 0 10px">Игра прячет системный курсор и рисует свой ровно там,
          где считает указатель. Видимое становится настоящим — промахов не остаётся.</div>
        <div class="gs-line"><span class="lbl">Поправка по горизонтали</span>
          <span class="val">${cur.dx}</span>
          <button class="gs-b" data-a="cdx" data-v="-4">−4</button>
          <button class="gs-b" data-a="cdx" data-v="4">+4</button></div>
        <div class="gs-line"><span class="lbl">Поправка по вертикали</span>
          <span class="val">${cur.dy}</span>
          <button class="gs-b" data-a="cdy" data-v="-4">−4</button>
          <button class="gs-b" data-a="cdy" data-v="4">+4</button>
          <button class="gs-b" data-a="creset">сброс</button></div>
        <div class="gs-meta">Поправка нужна, если системный курсор оставлен: игра будет
          пересчитывать координаты на заданный сдвиг.</div>
      </div>`;
    h += `<div class="gs-card"><h4>Что сделала совместимость</h4>
      <div class="gs-line"><span class="lbl">Починка регистра имён файлов</span>
        <span class="val">${cf ? (cf.работает ? cf.исправлено + ' шт.' : 'не нужна') : '—'}</span></div>
      <div class="gs-line"><span class="lbl">Неудачные загрузки</span>
        <span class="val">${rep ? rep['неудачные загрузки'] : '—'}</span></div>
      <div class="gs-line"><span class="lbl">Данные игры</span>
        <span class="val">${S.idx && S.idx.degraded ? 'зашифрованы' : 'разобраны'}</span></div>
      <div class="gs-line"><span class="lbl">Всего в индексе</span>
        <span class="val">${S.idx ? S.idx.switches.length + ' / ' + S.idx.variables.length + ' / ' + S.idx.items.length : '—'}</span></div>`;
    const errs = (rep && rep['ошибки']) || [];
    if (errs.length) {
      h += '<div class="gs-meta" style="margin-top:8px;color:#e8b355">Перехвачены ошибки игры:<br>'
        + errs.map(esc).join('<br>') + '</div>';
    }
    return h + '</div>';
  }

  function elizaWhere() {
    const p = [];
    try {
      const info = window.$dataMapInfos && window.$gameMap && $dataMapInfos[$gameMap.mapId()];
      if (info && info.name) p.push(hintText.map + ' ' + info.name);
      const lead = window.$gameParty && $gameParty.leader && $gameParty.leader();
      if (lead) p.push(hintText.leader + ' ' + lead.name() + ', ' + hintText.lvl + ' ' + lead.level);
      if (window.$gameParty) p.push(hintText.party + ' ' + $gameParty.members().length + ', ' + hintText.gold + ' ' + $gameParty.gold());
    } catch (e) { /* No known location until the game loads. */ }
    return p.join('; ');
  }

  function elizaPost(path, data) {
    const env = typeof process === 'undefined' ? {} : process.env || {};
    const port = Number(env.GAMESMITH_ELYSIUM_PORT);
    const key = env.GAMESMITH_HINT_KEY;
    return new Promise((ok, bad) => {
      if (!key || !Number.isInteger(port) || port < 1 || port > 65535 || typeof require !== 'function') {
        return bad(new Error(hintText.launch));
      }
      const http = require('http');
      const body = JSON.stringify(data);
      const req = http.request({ host: '127.0.0.1', port, path, method: 'POST', headers: {
        'Content-Type': 'application/json', 'X-GameSmith-Hint': key,
        'Content-Length': Buffer.byteLength(body) } }, (res) => {
        let text = '';
        res.setEncoding('utf8');
        res.on('error', bad);
        res.on('data', (chunk) => {
          text += chunk;
          if (text.length > 16384) res.destroy(new Error(hintText.tooLong));
        });
        res.on('end', () => {
          try {
            const answer = JSON.parse(text);
            if (res.statusCode !== 200) bad(new Error(answer.error || res.statusCode));
            else ok(answer);
          } catch (error) { bad(error); }
        });
      });
      req.on('error', bad);
      req.setTimeout(100000, () => req.destroy(new Error(hintText.timeout)));
      req.end(body);
    });
  }

  function askEliza(level) {
    const E = S.eliza;
    const q = E.q.trim();
    if (!q) { toast(hintText.missing); return; }
    const title = (S.idx && S.idx.title) || (window.$dataSystem && $dataSystem.gameTitle) || document.title || hintText.game;
    E.busy = true; E.answer = ''; E.queued = false;
    elizaPost('/api/gamesmith/hint', { game: title, question: q, level, where: elizaWhere() })
      .then((j) => { E.answer = j.text || hintText.empty; E.queued = !!j.queued; })
      .catch((e) => { E.answer = hintText.failed + ' ' + e.message; })
      .finally(() => { E.busy = false; render(); });
  }

  function secEliza() {
    const E = S.eliza;
    return `<h3 class="gs-h">${hintText.ask}</h3>
      <p class="gs-sub">${hintText.intro}</p>
      <div class="gs-card"><h4>${hintText.where}</h4>
        <textarea id="gs-eliza-q" rows="3" maxlength="600" style="width:100%;box-sizing:border-box" placeholder="${hintText.example}">${esc(E.q)}</textarea>
        <div class="gs-line" style="margin-top:8px"><span class="lbl">${hintText.level}</span><span class="val"></span>
          <button class="gs-b" data-a="eliza" data-v="1" ${E.busy ? 'disabled' : ''}>${hintText.subtle}</button>
          <button class="gs-b" data-a="eliza" data-v="2" ${E.busy ? 'disabled' : ''}>${hintText.next}</button>
          <button class="gs-b" data-a="eliza" data-v="3" ${E.busy ? 'disabled' : ''}>${hintText.solve}</button></div>
      </div>
      ${E.busy ? `<div class="gs-card"><div class="gs-meta">${hintText.thinking}</div></div>` : ''}
      ${E.answer ? `<div class="gs-card"><h4>${E.queued ? hintText.later : hintText.eliza}</h4><div>${esc(E.answer)}</div></div>` : ''}`;
  }

  const RENDER = {
    eliza: secEliza, actions: secActions,
    party: secParty, items: secItems, world: secWorld, battle: secBattle,
    flags: secFlags, watch: secWatch, search: secSearch, system: secSystem,
  };


  let root, body, nav, qInput, toastEl, closeBtn, previousFocus;

  function build() {
    const st = document.createElement('style');
    st.textContent = CSS;
    document.head.appendChild(st);

    root = document.createElement('div');
    root.id = 'gs-root';
    root.innerHTML = `<div id="gs-back"></div><div id="gs-win" role="dialog" aria-modal="true" aria-label="GameSmith">
      <div id="gs-head"><b>GameSmith</b><span class="sub" id="gs-sub"></span>
        <input id="gs-q" aria-label="Поиск по разделу" placeholder="Поиск…" spellcheck="false">
        <button id="gs-close" type="button" class="gs-b">Закрыть</button></div>
      <nav id="gs-nav" aria-label="Разделы меню"></nav><div id="gs-body"></div>
      <div id="gs-foot"><span>F10 / Esc · закрыть &nbsp; Ctrl+F · поиск</span><span id="gs-cnt"></span></div>
      <div id="gs-toast" role="status"></div></div>`;
    document.body.appendChild(root);

    body = root.querySelector('#gs-body');
    nav = root.querySelector('#gs-nav');
    qInput = root.querySelector('#gs-q');
    toastEl = root.querySelector('#gs-toast');
    closeBtn = root.querySelector('#gs-close');

    nav.innerHTML = SECTIONS.map(([k, label]) => (label === null
      ? `<div class="grp">${esc(k.replace('— ', ''))}</div>`
      : `<button data-s="${k}">${esc(label)}</button>`)).join('');
    nav.addEventListener('click', (e) => {
      const b = e.target.closest('button[data-s]');
      if (!b) return;
      S.section = b.dataset.s;
      S.query = '';
      qInput.value = '';
      render(true);
    });

    root.querySelector('#gs-back').addEventListener('mousedown', () => toggle(false));
    closeBtn.addEventListener('click', () => { toggle(false); clearInput(); });
    qInput.addEventListener('input', () => { S.query = qInput.value; render(true); });

    ['keydown', 'keyup', 'keypress', 'mousedown', 'mouseup', 'click',
      'wheel', 'touchstart', 'touchend', 'contextmenu'].forEach((ev) => {
      root.addEventListener(ev, (e) => e.stopPropagation(), false);
    });

    body.addEventListener('click', onAction);
    body.addEventListener('input', (e) => { if (e.target.id === 'gs-eliza-q') S.eliza.q = e.target.value; });
    body.addEventListener('keydown', (e) => { if (e.target.id === 'gs-eliza-q') e.stopPropagation(); });
    body.addEventListener('change', onAction);
  }

  function toast(m) {
    if (!toastEl) return;
    toastEl.textContent = m;
    toastEl.classList.add('on');
    clearTimeout(toast._t);
    toast._t = setTimeout(() => toastEl.classList.remove('on'), 1700);
  }


  function render(resetScroll = false) {
    if (!root) return;
    root.classList.toggle('on', S.open);
    if (!S.open) return;
    root.querySelector('#gs-sub').textContent = S.idx
      ? `${S.idx.engine} · ${S.idx.title || 'без названия'}${S.idx.degraded ? ' · данные зашифрованы, меню урезано' : ''}`
      : 'данные грузятся…';
    nav.querySelectorAll('button[data-s]').forEach((b) => {
      const selected = b.dataset.s === S.section;
      b.classList.toggle('on', selected);
      b.setAttribute('aria-current', selected ? 'true' : 'false');
    });
    const fn = RENDER[S.section] || secParty;
    const top = body.scrollTop;
    const active = document.activeElement;
    const focused = body.contains(active) && active.dataset.a ? active.dataset : null;
    body.innerHTML = fn();
    body.scrollTop = resetScroll ? 0 : top;
    if (focused && !resetScroll) {
      const button = [...body.querySelectorAll('[data-a]')].find((el) =>
        ['a', 'id', 'v', 'k', 'i'].every((key) => el.dataset[key] === focused[key]));
      if (button) button.focus({ preventScroll: true });
    }
    const n = body.querySelectorAll('.gs-row').length;
    root.querySelector('#gs-cnt').textContent = n ? `${n} записей` : '';
    qInput.style.visibility = ['items', 'world', 'flags', 'search'].includes(S.section) ? 'visible' : 'hidden';
  }

  function toggle(v) {
    S.open = v === undefined ? !S.open : v;
    if (S.open) previousFocus = document.activeElement;
    if (S.open && !toggle._iso) {
      const win = root.querySelector('#gs-win');
      const iso = document.createElement('div');
      iso.id = 'gs-iso';
      iso.style.backgroundImage = `url(${contourImage(1140, 820)})`;
      win.prepend(iso);
      toggle._iso = true;
    }
    render();
    if (S.open) (qInput.style.visibility === 'visible' ? qInput : closeBtn).focus();
    else if (previousFocus && previousFocus.isConnected) previousFocus.focus();
  }

  function onAction(ev) {
    const el = ev.target.closest('[data-a]');
    if (!el) return;
    const a = el.dataset.a, id = +el.dataset.id, v = el.dataset.v, k = el.dataset.k;
    const section = S.section;
    const A = () => OPS.actor(id);
    S.__own = true;
    try {
      switch (a) {
        case 'custom': {
          const x = ((S.idx && S.idx.actions) || []).find((item) => item.id === el.dataset.id);
          if (!x) break;
          const n = Number(x.value), target = Number(x.target);
          switch (x.kind) {
            case 'switch_on': OPS.setSw(target, true); break;
            case 'switch_off': OPS.setSw(target, false); break;
            case 'variable_set': OPS.setVa(target, n); break;
            case 'variable_add': OPS.setVa(target, Number(OPS.va(target)) + n); break;
            case 'item_add': OPS.setItem('i', target, OPS.count('i', target) + n); break;
            case 'gold_add': OPS.setGold(OPS.gold() + n); break;
            default: throw new Error('неизвестный тип действия');
          }
          toast('готово: ' + x.label);
          break;
        }
        case 'sw': OPS.setSw(id, !OPS.sw(id)); break;
        case 'swlock': OPS.freezeSw(id); break;
        case 'vaset': OPS.setVa(id, +v); break;
        case 'vainput': if (ev.type === 'change') OPS.setVa(id, +el.value || 0); break;
        case 'valock': OPS.freezeVa(id); break;
        case 'item': OPS.setItem(k, id, OPS.count(k, id) + +v); break;
        case 'itemset': OPS.setItem(k, id, +v); break;
        case 'gold': OPS.setGold(OPS.gold() + +v); break;
        case 'goldinput': if (ev.type === 'change') OPS.setGold(+el.value || 0); break;
        case 'tp': OPS.teleport(id, +el.dataset.x, +el.dataset.y); return;
        case 'pick': S.actorId = id; break;
        case 'full': A() && A().recoverAll(); break;
        case 'healall': OPS.healAll(); toast('отряд восстановлен'); break;
        case 'lvl': A() && OPS.levelTo(A(), A().level + +v); break;
        case 'lvlmax': A() && OPS.levelTo(A(), A().maxLevel()); break;
        case 'lvlall': OPS.members().forEach((m) => OPS.levelTo(m, m.level + +v)); break;
        case 'par': A() && OPS.addParam(A(), +el.dataset.i, +v); break;
        case 'parr': A() && A().addParam(+el.dataset.i, -A()._paramPlus[+el.dataset.i]); break;
        case 'skills': A() && (OPS.learnAll(A()), toast('навыки класса выучены')); break;
        case 'speed': S.speed = +v; save(); break;
        case 'tgl': S[k] = !S[k]; save(); toast(S[k] ? 'включено' : 'выключено'); break;
        case 'filter': S.flagFilter = k; break;
        case 'snap': takeSnapshot(); toast('слепок снят'); break;
        case 'win': if ($gameParty.inBattle()) BattleManager.processVictory(); break;
        case 'esc': if ($gameParty.inBattle()) BattleManager.processAbort(); break;
        case 'actor': S.section = 'party'; S.actorId = id; break;
        case 'cur': CM.cursor && CM.cursor.setMode(v); break;
        case 'cdx': CM.cursor && CM.cursor.setOffset(CM.cursor.state.dx + +v, CM.cursor.state.dy); break;
        case 'cdy': CM.cursor && CM.cursor.setOffset(CM.cursor.state.dx, CM.cursor.state.dy + +v); break;
        case 'creset': CM.cursor && CM.cursor.setOffset(0, 0); break;
        case 'eliza': askEliza(+v); break;
        default: break;
      }
    } catch (e) {
      toast('не вышло: ' + e.message);
    } finally {
      S.__own = false;
    }
    render(section !== S.section);
  }


  const clearInput = () => {
    try { if (window.Input && Input.clear) Input.clear(); } catch (e) { /* Empty */ }
    try { if (window.TouchInput && TouchInput.clear) TouchInput.clear(); } catch (e) { /* Empty */ }
  };

  function onKey(e) {
    if (e.type === 'keydown' && e.key === 'F10') {
      e.preventDefault(); e.stopPropagation();
      if (!e.repeat) { toggle(); clearInput(); }
      return;
    }
    if (!S.open) return;
    if (e.type === 'keydown' && e.key === 'Escape') {
      e.preventDefault(); e.stopPropagation(); toggle(false); clearInput(); return;
    }
    if (e.type === 'keydown' && (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'f') {
      e.preventDefault(); e.stopPropagation();
      if (qInput.style.visibility !== 'visible') { S.section = 'search'; render(true); }
      qInput.focus(); qInput.select();
      return;
    }
    if (e.type === 'keydown' && e.key === 'Tab') {
      const controls = [...root.querySelectorAll('button:not(:disabled), input:not(:disabled)')]
        .filter((el) => el.getClientRects().length && el.style.visibility !== 'hidden');
      if (controls.length) {
        const at = controls.indexOf(document.activeElement);
        const step = e.shiftKey ? -1 : 1;
        const next = at < 0 ? (e.shiftKey ? controls.length - 1 : 0) : (at + step + controls.length) % controls.length;
        e.preventDefault(); e.stopPropagation(); controls[next].focus();
        return;
      }
    }
    if (!root || !root.contains(e.target)) e.stopPropagation();
  }

  async function boot() {
    load();
    build();
    await loadIndex();
    try { installHooks(); } catch (e) { console.warn('[gamesmith] перехваты не встали:', e); }
    window.addEventListener('keydown', onKey, true);
    window.addEventListener('keyup', onKey, true);
    tick();
    console.log('[gamesmith] меню готово — F10. Флагов '
      + S.idx.switches.length + ', чисел ' + S.idx.variables.length
      + ', предметов ' + S.idx.items.length + (S.idx.degraded ? ' (данные зашифрованы)' : ''));
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => setTimeout(boot, 500));
  } else {
    setTimeout(boot, 500);
  }
})();
