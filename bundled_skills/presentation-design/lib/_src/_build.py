"""Build five self-contained presentation showcases from local templates."""
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parent.parent
SRC = LIB / "_src"

HEAD = '''<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
{links}
<style>
{css}
/* Showcase layout */
{chrome}
{extra}
</style></head><body class="{theme}"{attrs}>
{body}
<script>
{js}
</script></body></html>'''

SHOWCASE_CSS = '''
:root{--sans:"Golos Text","Segoe UI",system-ui,sans-serif;--mono:"JetBrains Mono",ui-monospace,monospace;
  --display:var(--sans);--body:var(--sans)}
body{font-family:var(--body)}
.sc-head{max-width:1240px;margin:0 auto;padding:clamp(40px,7vw,96px) clamp(16px,4vw,48px) clamp(24px,4vw,48px);
  display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:0 clamp(12px,2vw,28px);border-bottom:1.5px solid var(--ink)}
.sc-file{grid-column:1/-1;display:flex;flex-wrap:wrap;gap:6px 22px;font:500 13px/1.4 var(--mono);color:var(--dim);margin-bottom:clamp(20px,3vw,40px)}
.sc-file b{color:var(--ink);font-weight:600}
.sc-head h1{grid-column:1/9;font:800 clamp(44px,7.4vw,112px)/.9 var(--display);letter-spacing:-.05em;text-wrap:balance}
.sc-head .lead{grid-column:9/13;align-self:end;font-size:clamp(16px,1.3vw,19px);color:var(--dim);max-width:none}
.sc-body{max-width:1240px;margin:0 auto;padding:0 clamp(16px,4vw,48px) clamp(48px,6vw,96px);
  display:grid;grid-template-columns:200px minmax(0,1fr);gap:clamp(20px,4vw,64px)}
.sc-toc{position:sticky;top:0;align-self:start;padding-top:28px;max-height:100vh;overflow:auto}
.sc-toc ol{list-style:none;display:grid;gap:2px;counter-reset:t}
.sc-toc a{display:block;padding:5px 0;color:var(--dim);text-decoration:none;font-size:14px;border-bottom:1px solid transparent}
.sc-toc a:hover{color:var(--ink);border-bottom-color:var(--line)}
.sc-toc a:focus-visible{outline:2px solid var(--accent)}
.spec{padding:clamp(28px,4vw,52px) 0;border-bottom:1px solid var(--line);display:grid;gap:clamp(16px,2vw,24px);min-width:0;
  scroll-margin-top:12px}
.spec-h{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:8px 32px;align-items:end}
.spec-h h2{font:750 clamp(24px,2.4vw,34px)/1.05 var(--display);letter-spacing:-.03em}
.spec-h p{color:var(--dim);font-size:15px;max-width:52ch}
.spec-h p b{color:var(--ink);font-weight:600}
.cls{display:flex;flex-wrap:wrap;gap:6px;grid-column:1/-1}
.cls code{font:500 12px/1 var(--mono);padding:5px 7px;border:1px solid var(--line);border-radius:4px;color:var(--ink);background:var(--surface)}
.stage{min-width:0}
.sc-foot{max-width:1240px;margin:0 auto;padding:24px clamp(16px,4vw,48px) 48px;font-size:14px;color:var(--dim);
  display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}
@media(max-width:900px){
  .sc-head h1,.sc-head .lead{grid-column:1/-1}.sc-head .lead{margin-top:18px}
  .sc-body{grid-template-columns:1fr}
  .sc-toc{position:static;padding-top:16px;max-height:none}
  .sc-toc ol{display:flex;flex-wrap:wrap;gap:4px 14px}
  .spec-h{grid-template-columns:1fr}
}
'''

SHOWCASES = {
    "components": ("Блоки — библиотека presentation-design", "t-sand",
                   ("family=Lora:ital,wght@1,400..600",)),
    "charts": ("Графики на SVG — библиотека presentation-design", "t-ink", ()),
    "svg-effects": ("SVG-приёмы — библиотека presentation-design", "t-forest", ()),
    "effects": ("Эффекты — библиотека presentation-design", "t-carbon", (), " data-cursor"),
    "styles": ("Шестнадцать стилей — библиотека presentation-design", "t-ink", (
        "family=Playfair+Display:ital,wght@0,400..900;1,400..700",
        "family=Source+Serif+4:ital,wght@0,400..700;1,400",
        "family=Roboto+Slab:wght@300..700", "family=Roboto+Mono:wght@400;500",
        "family=Handjet:wght@300..700", "family=PT+Mono", "family=Dela+Gothic+One",
        "family=Geologica:wght@400..900", "family=Nunito:wght@400..900",
        "family=Comfortaa:wght@400..700", "family=Manrope:wght@300..800",
        "family=Cormorant+Garamond:ital,wght@0,300..700;1,300..500",
        "family=Russo+One", "family=Exo+2:wght@400..800",
        "family=Unbounded:wght@300..800", "family=Oi", "family=Rubik:wght@400..900",
        "family=Lora:ital,wght@0,400..700;1,400..600",
        "family=Commissioner:wght@400..600", "family=Wix+Madefor+Display:wght@400..800")),
}

LIB_CSS = ("tokens.css", "motion.css", "layouts.css", "ui.css", "fonts.css", "atmosphere.css")
LIB_JS = ("interactions.js", "effects.js", "effects-modern.js")



def build(name: str) -> None:
    title, theme, fonts, *rest = SHOWCASES[name]
    attrs = rest[0] if rest else ""
    css = "\n".join((LIB / f).read_text(encoding="utf-8") for f in LIB_CSS)
    if name == "styles":
        css += "\n" + (LIB / "styles.css").read_text(encoding="utf-8")
    js = "\n".join((LIB / f).read_text(encoding="utf-8") for f in LIB_JS)
    body = (SRC / f"_{name}_body.html").read_text(encoding="utf-8")
    extra_f = SRC / f"_{name}_extra.css"
    extra = extra_f.read_text(encoding="utf-8") if extra_f.exists() else ""
    links = ""
    out = HEAD.format(title=title, links=links, css=css, chrome=SHOWCASE_CSS,
                      extra=extra, theme=theme, attrs=attrs, body=body, js=js)
    (LIB / f"{name}.html").write_text(out, encoding="utf-8")
    print(f"{name}.html - {len(out)} characters")


if __name__ == "__main__":
    for n in (sys.argv[1:] or SHOWCASES):
        build(n)
