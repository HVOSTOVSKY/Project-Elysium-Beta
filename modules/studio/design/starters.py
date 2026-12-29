"""Provide templates for pages, apps, slide decks and components."""

from __future__ import annotations

KINDS = ("page", "app", "deck", "component")
KIND_WORDS = {"page": "страница или лендинг", "app": "экран приложения",
              "deck": "презентация (слайды)", "component": "лист компонентов"}

BASE_CSS = """
:root{
  --bg:#f7f5f2; --surface:#ffffff; --text:#1d1b22; --muted:#5f5a68;
  --error:#ae1837; --accent:#5b3fd1; --accent-ink:#ffffff; --line:#e4e0ea;
  --radius:14px; --shadow:0 1px 2px rgba(20,16,30,.06),0 8px 24px rgba(20,16,30,.08);
  --s1:4px; --s2:8px; --s3:12px; --s4:16px; --s5:24px; --s6:32px; --s7:48px; --s8:72px;
  --t-xs:.8125rem; --t-s:.9375rem; --t-m:1rem; --t-l:1.25rem; --t-xl:1.75rem;
  --t-2xl:2.5rem; --t-3xl:clamp(2.5rem,6vw,4.5rem);
  --font:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
  --display:var(--font);
}
@media (prefers-color-scheme:dark){:root{
  --bg:#141218; --surface:#1d1a24; --text:#efeaf6; --muted:#a59fb2;
  --error:#ff92aa; --accent:#a88bff; --accent-ink:#141218; --line:#2e2a38;
  --shadow:0 1px 2px rgba(0,0,0,.4),0 8px 24px rgba(0,0,0,.35);
}}
*{box-sizing:border-box} html{-webkit-text-size-adjust:100%}
body{overflow-wrap:anywhere;margin:0;background:var(--bg);color:var(--text);font:400 var(--t-m)/1.55 var(--font)}
h1,h2,h3{font-family:var(--display);line-height:1.12;margin:0 0 var(--s4);letter-spacing:-.01em}
h1{font-size:var(--t-3xl)} h2{font-size:var(--t-2xl)} h3{font-size:var(--t-xl)}
p{margin:0 0 var(--s4);max-width:65ch} .muted{color:var(--muted)}
a{color:var(--accent)} img{max-width:100%;height:auto;display:block}
.btn{display:inline-flex;align-items:center;gap:var(--s2);min-height:44px;padding:0 var(--s5);
  border-radius:999px;border:1px solid transparent;background:var(--accent);color:var(--accent-ink);
  font:600 var(--t-s)/1 var(--font);text-decoration:none;cursor:pointer;transition:transform .15s,box-shadow .15s}
.btn:hover:not(:disabled){transform:translateY(-1px);box-shadow:var(--shadow)}
.btn.ghost{background:transparent;color:var(--text);border-color:var(--muted)}
:focus-visible{outline:3px solid var(--accent);outline-offset:3px;border-radius:6px}
.card{background:var(--surface);border:1px solid var(--line);border-radius:var(--radius);padding:var(--s5)}
@media (prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important}}
"""

BODIES = {
    "page": """<header class="wrap nav"><b>{title}</b>
  <nav><a href="#about">О нас</a> <a class="btn" href="#go">Начать</a></nav></header>
<main>
  <section class="wrap hero">
    <p class="muted">Подзаголовок — кто и для кого</p>
    <h1>{title}: главный тезис одной фразой</h1>
    <p>Одно-два предложения пользы. Заготовка — перестрой по брифу.</p>
    <div class="actions"><a class="btn" href="#go">Главное действие</a><a class="btn ghost" href="#about">Подробнее</a></div>
  </section>
  <section class="wrap" id="about"><h2>Почему это работает</h2><p>Аргумент с цифрой и базой.</p></section>
  <section class="wrap" id="go"><h2>Первый шаг</h2><p>Опиши, что нужно для старта и сколько времени он займёт.</p></section>
</main>
<footer class="wrap muted">© {title}</footer>""",
    "app": """<div class="app">
  <aside class="side"><b>{title}</b><nav>
    <a href="#overview">Обзор</a><a href="#projects">Проекты</a>
    <a href="#team">Команда</a><a href="#settings">Настройки</a></nav></aside>
  <main class="main" id="overview">
    <header class="top"><h1 class="h">Обзор</h1><a class="btn" href="#new">Создать проект</a></header>
    <div class="grid">
      <section class="card"><h2 class="h">Просмотры</h2><p class="big">1 284</p><p class="muted">+12% к прошлой неделе</p></section>
      <section class="card" id="projects"><h2 class="h">Проекты</h2><p id="empty">Добавьте первый проект для этой сессии.</p>
        <ul id="items" aria-live="polite"></ul>
        <form><label for="new">Название</label><input id="new" required maxlength="80">
          <button class="btn">Создать</button></form></section>
      <section class="card" id="team"><h2 class="h">Команда</h2><p>Только вы</p></section>
      <section class="card" id="settings"><h2 class="h">Настройки</h2>
        <label><input type="checkbox" id="compact"> Компактные карточки</label></section>
    </div>
  </main>
</div>
<script>
const field=document.getElementById('new');
field.form.addEventListener('submit',event=>{
  event.preventDefault();
  const title=field.value.trim();
  if(!title){field.value='';field.reportValidity();return}
  const item=document.createElement('li');
  item.textContent=title;
  document.getElementById('items').append(item);
  document.getElementById('empty').hidden=true;
  field.value='';field.focus();
});
document.getElementById('compact').addEventListener('change',event=>{
  document.querySelector('.grid').classList.toggle('compact',event.target.checked);
});
</script>""",
    "deck": """<main class="deck">
  <section class="slide on"><p class="muted">{title}</p><h1>Вывод — в заголовке слайда</h1></section>
  <section class="slide"><h2>Один тезис на экран</h2><p>Цифра с базой и периодом.</p></section>
  <section class="slide"><h2>Что дальше</h2><p>Одно действие.</p></section>
  <div class="pager">
    <button type="button" class="btn ghost" aria-label="Предыдущий слайд">←</button>
    <span aria-live="polite" aria-atomic="true"></span>
    <button type="button" class="btn ghost" aria-label="Следующий слайд">→</button>
  </div>
</main>
<script>
const slides=Array.from(document.querySelectorAll('.slide'));
const [prev,next]=document.querySelectorAll('.pager button');
let current=0;
function go(n){
  slides[current].classList.remove('on');
  current=(n+slides.length)%slides.length;
  slides[current].classList.add('on');
  document.querySelector('.pager span').textContent=(current+1)+' / '+slides.length;
  window.scrollTo(0,0);
}
prev.addEventListener('click',()=>go(current-1));
next.addEventListener('click',()=>go(current+1));
addEventListener('keydown',e=>{
  if(e.altKey||e.ctrlKey||e.metaKey||e.defaultPrevented||e.target.isContentEditable||
     e.target.closest('input,select,textarea')||(e.key===' '&&e.target.closest('button,a')))return;
  const keys={ArrowRight:current+1,' ':current+1,ArrowLeft:current-1,Home:0,End:slides.length-1};
  if(Object.hasOwn(keys,e.key)){e.preventDefault();go(keys[e.key])}
});
go(0);
</script>""",
    "component": """<main class="wrap sheet">
  <h1>{title}</h1><p class="muted">Каждый компонент — во всех состояниях.</p>
  <h2>Кнопки</h2><div class="row">
    <button class="btn">Обычная</button><button class="btn ghost">Вторичная</button>
    <button class="btn" disabled>Недоступна</button></div>
  <h2>Поле</h2><label class="field">Почта<input type="email" placeholder="you@mail.ru"></label>
  <label class="field err">С ошибкой<input type="email" value="не почта" aria-invalid="true" aria-describedby="hint"><span id="hint">Нужен адрес вида you@mail.ru</span></label>
  <h2>Карточка</h2><article class="card"><h3>Заголовок</h3><p class="muted">Описание</p></article>
</main>""",
}

KIND_CSS = {
    "page": """.wrap{width:min(1120px,100% - 2*var(--s5));margin-inline:auto}
.nav,.nav nav,.top,.actions{flex-wrap:wrap;gap:var(--s3)} .actions{display:flex}
.nav{display:flex;justify-content:space-between;align-items:center;padding:var(--s4) 0}
.nav nav{display:flex;gap:var(--s4);align-items:center}
.hero{padding:var(--s8) 0} section{padding:var(--s7) 0} footer{padding:var(--s6) 0}""",
    "app": """.app{display:grid;grid-template-columns:240px minmax(0,1fr);min-height:100vh}
.side{border-right:1px solid var(--line);padding:var(--s5);display:flex;flex-direction:column;gap:var(--s5)}
.side nav{display:flex;flex-direction:column;gap:var(--s1)}
.side a{color:var(--muted);text-decoration:none;padding:var(--s2) var(--s3);border-radius:10px}
.side a:focus-visible,.side a:hover{background:var(--surface);color:var(--text)}
.card:target{border-color:var(--accent)} .card h2{margin-bottom:var(--s3)}
.compact .card{padding:var(--s3)} .compact{gap:var(--s3)}
form{display:grid;gap:var(--s2)} form button{justify-content:center}
#new{width:100%;min-width:0;min-height:44px;border:1px solid var(--muted);border-radius:8px;
  padding:var(--s2);font:inherit;color:var(--text);background:var(--bg)}
.top{display:flex;flex-wrap:wrap;gap:var(--s3);justify-content:space-between;align-items:center;padding:var(--s5) var(--s6)}
.h{font-size:var(--t-xl);margin:0} .grid{display:grid;gap:var(--s5);padding:0 var(--s6) var(--s6);
  grid-template-columns:repeat(auto-fit,minmax(min(260px,100%),1fr))} .big{font-size:var(--t-2xl);font-weight:700;margin:0}
@media (max-width:760px){.app{grid-template-columns:minmax(0,1fr);align-content:start}.side{border-right:0;border-bottom:1px solid var(--line)}
  .side nav{flex-direction:row;flex-wrap:wrap}.grid,.top,.side{padding:var(--s4)}}""",
    "deck": """.deck{min-height:100vh;min-height:100dvh;display:grid;grid-template-rows:1fr auto}
.slide{padding:clamp(24px,7vw,96px);display:none;flex-direction:column;justify-content:center}
.slide.on{display:flex} .pager{display:flex;align-items:center;justify-content:center;
  padding:var(--s4);gap:var(--s4);background:var(--surface);position:sticky;bottom:0}
.pager span{font-variant-numeric:tabular-nums}""",
    "component": """.wrap{width:min(960px,100% - 2*var(--s5));margin-inline:auto}
.sheet{padding:var(--s7) 0} .row{display:flex;flex-wrap:wrap;gap:var(--s3);margin-bottom:var(--s6)}
.btn[disabled]{opacity:.45;cursor:not-allowed;transform:none;box-shadow:none}
.field{display:grid;gap:var(--s1);max-width:360px;margin-bottom:var(--s4);font-size:var(--t-s)}
.field input{min-width:0;min-height:44px;padding:0 var(--s3);border:1px solid var(--muted);border-radius:10px;
  background:var(--surface);color:var(--text);font:inherit}
.field.err input{border-color:var(--error)} .field.err span{color:var(--error);font-size:var(--t-xs)}""",
}

def starter(title: str, kind: str = "page") -> str:
    """Return an editable page template for the given project kind."""
    from .studio import html_escape
    kind = kind if kind in KINDS else "page"
    safe = html_escape(title)
    return ("<!doctype html>\n<html lang=\"ru\">\n<head>\n<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            f"<title>{safe}</title>\n"
            "<!-- Бриф: шрифты <link> и палитру <style> вставь сюда как есть. -->\n"
            f"<style>{BASE_CSS}\n{KIND_CSS[kind]}</style>\n</head>\n<body>\n"
            f"{BODIES[kind].replace('{title}', safe)}\n</body>\n</html>\n")
