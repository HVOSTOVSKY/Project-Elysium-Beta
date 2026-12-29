"""Supply layout structures, directions, fonts, motion and techniques for a brief."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Skeleton:
    file: str
    about: str
    uses: tuple[str, ...]

SKELETONS = (
    Skeleton("deck-keys.html", "keyboard slides with one idea per screen",
             ("показ",)),
    Skeleton("retro-terminal.html", "terminal with a glowing line reveal",
             ("показ", "техника")),
    Skeleton("kinetic-type.html", "one idea in oversized moving type",
             ("показ", "лозунг")),
    Skeleton("longread-notes.html", "long-form article with margin notes",
             ("чтение",)),
    Skeleton("swiss-grid.html", "report on a strict grid with large figures",
             ("чтение", "цифры")),
    Skeleton("scroll-story.html", "scroll-driven narrative in full screens",
             ("история",)),
    Skeleton("editorial-spread.html", "asymmetric magazine spread",
             ("история", "чтение")),
    Skeleton("bento-grid.html", "modular grid with one dominant block",
             ("обзор",)),
    Skeleton("gallery-cards.html", "filterable card collection",
             ("обзор",)),
    Skeleton("numbers-dashboard.html", "single-screen status overview",
             ("цифры",)),
    Skeleton("before-after.html", "before and after comparison",
             ("цифры", "история")),
    Skeleton("brutalist.html", "manifesto poster with bold planes",
             ("лозунг",)),
    Skeleton("landing-hero.html", "product landing page", ("сайт",)),
    Skeleton("app-ui.html", "application screen", ("сайт", "техника")),
    Skeleton("product-3d.html", "CSS product model in three dimensions", ("сайт",)),
    Skeleton("canvas-hero.html", "animated canvas behind the headline",
             ("сайт", "лозунг")),
    Skeleton("hero-3d.html", "lit Three.js scene", ("сайт", "техника")),

    Skeleton("pitch-deck.html", "keyboard-driven investor pitch with a 7/5 split and one supporting figure", ("показ", "цифры", "история")),
    Skeleton("keynote-quotes.html", "keynote with large quotes and keywords, N for speaker notes", ("показ", "лозунг")),
    Skeleton("annual-report.html", "annual report with headline figures, SVG data charts and footnotes", ("чтение", "цифры", "обзор")),
    Skeleton("explainer-steps.html", "guided process with diagram navigation, glossary hints and a self-check", ("техника", "чтение")),
    Skeleton("case-study.html", "case study with an outcome headline, weekly milestones and comparison slider", ("история", "цифры", "чтение")),
    Skeleton("data-story.html", "sticky chart that updates as the reader scrolls through the narrative", ("история", "цифры")),
    Skeleton("product-launch.html", "product launch with 7/5 rows, specifications and one recommended plan", ("сайт", "обзор")),
    Skeleton("event-poster.html", "event poster with a large date, lineup, timetable and directions", ("лозунг", "сайт")),
    Skeleton("magazine-cover.html", "magazine cover with a figure in front of the masthead and a contents page", ("показ", "обзор")),
    Skeleton("tech-teardown.html", "engineering walkthrough with a diagram index, code and measurement table", ("техника", "чтение")),
    Skeleton("timeline.html", "timeline grouped by era with events on both sides of the axis", ("история",)),
    Skeleton("decision-compare.html", "decision aid with weighted results, sliders and risks", ("цифры", "чтение")),
    Skeleton("cv-resume.html", "one-page A4 resume ready for printing",
             ("чтение",)),
    Skeleton("tabletop-campaign.html", "tabletop campaign handout with parchment, character sheet and route map", ("история", "обзор")),
)

USE_WORDS = {
    "показ": ("presentation", "slide", "keynote", "pitch", "プレゼン", "スライド", "演示文稿", "幻灯片",
              "выступ", "доклад", "слайд", "питч", "защит", "презентац",
              "конференц", "лекци"),
    "чтение": ("report", "analysis", "article", "research", "レポート", "記事", "報告", "报告", "研究", "分析",
              "отчет", "отчёт", "итог", "квартал", "аналит", "исследов",
               "статья", "лонгрид", "разбор"),
    "история": ("story", "case study", "timeline", "物語", "事例", "故事", "案例", "时间线",
              "истори", "кейс", "рассказ", "путь", "хроник", "как мы"),
    "обзор": ("portfolio", "gallery", "collection", "catalog", "ポートフォリオ", "ギャラリー", "作品集", "画廊", "目录",
              "портфолио", "подборк", "галере", "каталог", "возможност",
              "коллекц"),
    "цифры": ("dashboard", "metrics", "sales", "budget", "ダッシュボード", "売上", "指标", "销售", "预算",
              "цифр", "метрик", "дашборд", "показател", "сравн", "рост",
              "продаж", "бюджет"),
    "лозунг": ("poster", "announcement", "manifesto", "ポスター", "告知", "海报", "公告",
              "манифест", "афиш", "анонс", "лозунг", "приглаш", "постер",
               "плакат"),
    "сайт": ("website", "landing page", "product", "アプリ", "サイト", "製品", "网站", "应用", "产品",
              "лендинг", "сайт", "продукт", "приложен", "сервис", "стартап"),
    "техника": ("code", "server", "engineering", "コード", "サーバー", "代码", "服务器", "架构",
              "код", "лог", "архитект", "систем", "сервер", "инжен",
                "техн", "api", "база данных"),
}

@dataclass(frozen=True)
class Direction:
    css: str
    name: str
    dark: bool
    fonts: tuple[str, ...]
    words: tuple[str, ...] = field(default=())
    chroma: float = 0.16

    sheet: str = "styles.css"

DIRECTIONS = (
    Direction("s-swiss", "Swiss grid", False, ("гротеск", "строгое"),
              ("отчет", "аналит", "инвест", "финанс", "исследов"), 0.2),
    Direction("s-print", "letterpress", False, ("антиква", "газета"),
              ("стать", "лонгрид", "истори", "журнал")),
    Direction("s-blueprint", "blueprint", True, ("техно", "слэб"),
              ("архитект", "инжен", "систем", "схем")),
    Direction("s-fallout", "terminal", True, ("техно", "пиксель"),
              ("лог", "код", "отлад", "сервер")),
    Direction("s-punk", "punk poster", False, ("плакат", "зин"),
              ("афиш", "манифест", "концерт", "анонс"), 0.22),
    Direction("s-neobrut", "neo-brutalism", False, ("плакат", "гротеск"),
              ("стартап", "продукт", "анонс"), 0.2),
    Direction("s-aero", "Aero", False, ("мягкое", "гротеск"),
              ("продукт", "сервис", "люди")),
    Direction("s-clay", "clay", False, ("мягкое",),
              ("продукт", "дет", "обучен")),
    Direction("s-glass", "glass", True, ("гротеск", "техно"),
              ("продукт", "технолог", "приложен")),
    Direction("s-luxe", "luxury", True, ("люкс", "антиква"),
              ("премиум", "бренд", "мода", "ювелир"), 0.1),
    Direction("s-cyber", "cyberpunk", True, ("кибер", "техно"),
              ("игр", "кибер", "безопасн", "хакат"), 0.2),
    Direction("s-vapor", "vaporwave", True, ("ретро", "кибер"),
              ("музык", "ноч", "ностальг", "вечерин"), 0.2),
    Direction("s-y2k", "Y2K", False, ("ретро", "гротеск"),
              ("мода", "молодеж", "поп")),
    Direction("s-memphis", "Memphis", False, ("игровое", "мягкое"),
              ("дет", "игр", "праздник", "школ"), 0.2),
    Direction("s-organic", "organic", False, ("антиква", "мягкое"),
              ("природ", "эко", "еда", "сад", "здоров"), 0.1),
    Direction("s-sunset", "sunset", False, ("гротеск", "мягкое"),
              ("путешеств", "лето", "продукт", "событ")),
) + tuple(
    Direction(css, name, dark, fonts, words, chroma, sheet="styles-extra.css")
    for css, name, dark, fonts, words, chroma in (
        ("s-bauhaus", "Bauhaus", False, ("гротеск", "строгое"),
         ("обучен", "курс", "дизайн", "методич", "школ", "конструкц"), 0.2),
        ("s-constructivism", "constructivism", False, ("плакат",),
         ("манифест", "призыв", "запуск", "юбилей", "плакат", "лозунг"), 0.22),
        ("s-riso", "risograph", False, ("плакат", "зин"),
         ("фестивал", "лектор", "афиш", "анонс", "культур", "зин"), 0.2),
        ("s-newspaper", "newspaper", False, ("газета", "антиква"),
         ("новост", "дайджест", "итог", "хроник", "пресс-релиз", "выпуск"), 0.12),
        ("s-deco", "Art Deco", True, ("люкс",),
         ("гала", "приглаш", "вечер", "преми", "ресторан", "церемон"), 0.12),
        ("s-noir", "noir", True, ("люкс", "антиква"),
         ("расследов", "детектив", "инцидент", "тайн", "тизер"), 0.18),
        ("s-ma", "Japanese negative space", False, ("антиква", "строгое"),
         ("философ", "медитац", "чай", "стратег", "минимал", "спокойн"), 0.12),
        ("s-nordic", "Nordic", False, ("гротеск", "мягкое"),
         ("онбординг", "команд", "быт", "здоров", "hr"), 0.1),
        ("s-academia", "academia", True, ("антиква",),
         ("лекц", "диссертац", "литератур", "архив", "наук"), 0.12),
        ("s-solarpunk", "solarpunk", False, ("мягкое", "гротеск"),
         ("эколог", "энерг", "устойчив", "город", "климат", "будущ"), 0.16),
        ("s-botanical", "botanical", False, ("антиква",),
         ("биолог", "растен", "агро", "косметик", "сад"), 0.1),
        ("s-museum", "museum", True, ("строгое", "газета"),
         ("выставк", "экспозиц", "коллекц", "ретроспект", "музе"), 0.12),
        ("s-zine", "zine", False, ("зин",),
         ("сообществ", "воркшоп", "митап", "студент", "самиздат"), 0.2),
        ("s-acid", "acid graphics", True, ("плакат", "кибер"),
         ("рейв", "мерч", "дроп", "клуб", "релиз"), 0.22),
        ("s-carto", "cartography", False, ("слэб", "техно"),
         ("географ", "логистик", "экспедиц", "туризм", "маршрут",
          "дорожн"), 0.14),
        ("s-datasheet", "data sheet", False, ("строгое", "техно"),
         ("характерист", "спецификац", "регламент", "железо", "тз"), 0.16),
        ("s-pixel", "pixel art", True, ("пиксель",),
         ("игр", "геймифик", "квест", "уровн", "достижен", "хакатон"), 0.2),
        ("s-editorial-serif", "editorial serif", False, ("антиква", "люкс"),
         ("интервью", "журнал", "мод", "бренд", "архитектурн"), 0.1),
    )
)

EFFECTS: tuple[tuple[str, str, tuple[str, ...], str], ...] = (
    ("data-split", "assemble the headline letter by letter",
     ("запуск", "анонс", "манифест"), "effects-extra"),
    ("data-marquee", "place a marquee between sections",
     ("партнер", "клиент", "распродаж", "фестивал"), "effects-extra"),
    ("data-clip-reveal", "reveal a photograph or block with a wipe",
     ("кейс", "портфолио", "обложк"), "effects-extra"),
    ("data-text-mask", "fill one word with an animated gradient",
     ("бренд", "энерг", "свет"), "effects-extra"),
    ("data-compare", "compare before and after with a slider",
     ("редизайн", "ремонт", "было", "до и после"), "effects-extra"),
    ("data-stack", "stack step cards",
     ("этап", "шаг", "принцип", "преимуществ"), "effects-extra"),
    ("data-hscroll", "move a horizontal strip with vertical scrolling",
     ("хронолог", "дорожн", "путь", "галере"), "effects-extra"),
    ("data-typewriter", "type text with a visible caret",
     ("ассистент", "диалог", "чат", "терминал"), "effects-extra"),
    ("data-underline-draw", "underline the main phrase by hand",
     ("важн", "главн", "бесплатн"), "effects-extra"),
    ("data-ring", "animate a percentage ring into view",
     ("процент", "прогресс", "план", "kpi"), "effects-extra"),
    ("data-spotlight", "reveal a hidden layer under the pointer",
     ("тайн", "скрыт", "изнанк", "расследов"), "effects-extra"),
    ("data-scroll-progress", "show reading progress",
     ("стать", "лонгрид", "отчет", "инструкц"), "effects-extra"),
    ("data-kinetic-scroll", "move blocks in sync with scrolling",
     ("факт", "цифр", "истори"), "effects-extra"),
    ("data-tilt", "tilt a card toward the pointer",
     ("тариф", "товар", "билет", "премиум"), "effects-extra"),
    ("data-topo", "animate background contour lines",
     ("географ", "экспедиц", "карт", "исследов"), "effects-extra"),
    ("data-truchet", "rotate Truchet tiles in the background",
     ("сеть", "сети", "связ", "логистик", "систем"), "effects-extra"),
    ("data-flowfield", "draw flowing strokes on a canvas",
     ("поток", "данн", "нейросет", "энерг"), "effects-extra"),
    ("data-blob", "animate an organic shape with a breathing rhythm",
     ("забот", "здоров", "природ", "дет"), "effects-extra"),
    ("data-odometer", "roll the digits like an odometer",
     ("цифр", "рост", "продаж", "итог"), "effects"),
    ("data-scramble", "cycle through letters until the word resolves",
     ("код", "шифр", "безопасн", "хак"), "effects"),
    ("data-particles", "connect moving particles",
     ("сеть", "сети", "распределен", "блокчейн"), "effects"),
)
HEAVY_EFFECTS = {"data-flowfield", "data-particles"}

@dataclass(frozen=True)
class Fonts:
    display: str
    body: str
    kind: str
    display_fallback: str
    body_fallback: str = "system-ui, sans-serif"
    weights: str = "400;700"

    def link(self) -> str:
        fams = [self.display] if self.display == self.body else [
            self.display, self.body]
        query = "&".join(
            f"family={f.replace(' ', '+')}:wght@{self.weights}" for f in fams)
        return (f'<link href="https://fonts.googleapis.com/css2?{query}'
                f'&display=swap" rel="stylesheet">')

FONTS = (
    Fonts("Unbounded", "Onest", "гротеск", "'Arial Black', sans-serif"),
    Fonts("Geologica", "Onest", "гротеск", "'Segoe UI', sans-serif"),
    Fonts("Wix Madefor Display", "Golos Text", "гротеск", "sans-serif"),
    Fonts("Manrope", "Manrope", "строгое", "'Helvetica Neue', sans-serif"),
    Fonts("Golos Text", "Golos Text", "строгое", "'Helvetica Neue', sans-serif"),
    Fonts("Commissioner", "IBM Plex Sans", "строгое", "sans-serif"),
    Fonts("Sofia Sans Extra Condensed", "Sofia Sans", "плакат",
          "'Arial Narrow', sans-serif"),
    Fonts("Oswald", "PT Sans", "плакат", "'Arial Narrow', sans-serif"),
    Fonts("Dela Gothic One", "Golos Text", "плакат", "'Arial Black', sans-serif",
          weights="400"),
    Fonts("Rubik Mono One", "Rubik", "плакат", "'Courier New', monospace",
          weights="400"),
    Fonts("Climate Crisis", "Onest", "плакат", "'Arial Black', sans-serif",
          weights="400"),
    Fonts("Amatic SC", "Neucha", "зин", "cursive", weights="400;700"),
    Fonts("Rubik Wet Paint", "Rubik", "зин", "fantasy", weights="400"),
    Fonts("Tektur", "JetBrains Mono", "техно", "monospace",
          "'Courier New', monospace"),
    Fonts("Handjet", "Martian Mono", "техно", "monospace", "monospace"),
    Fonts("Roboto Slab", "Roboto Mono", "слэб", "'Rockwell', serif",
          "monospace"),
    Fonts("Kelly Slab", "Podkova", "слэб", "'Rockwell', serif", "serif",
          weights="400"),
    Fonts("Press Start 2P", "PT Mono", "пиксель", "monospace", "monospace",
          weights="400"),
    Fonts("Pixelify Sans", "Fira Code", "пиксель", "monospace", "monospace"),
    Fonts("Russo One", "Exo 2", "кибер", "'Arial Black', sans-serif",
          weights="400"),
    Fonts("Rubik Glitch", "Rubik", "кибер", "sans-serif", weights="400"),
    Fonts("Playfair Display", "Source Serif 4", "антиква", "Georgia, serif",
          "Georgia, serif"),
    Fonts("EB Garamond", "IBM Plex Sans", "антиква", "Garamond, serif"),
    Fonts("Literata", "Golos Text", "антиква", "Georgia, serif"),
    Fonts("Alegreya", "Fira Sans", "антиква", "Georgia, serif"),
    Fonts("Noto Serif Display", "Commissioner", "антиква", "Didot, serif"),
    Fonts("Yeseva One", "Lora", "антиква", "Georgia, serif", "Georgia, serif",
          weights="400"),
    Fonts("Old Standard TT", "PT Sans Narrow", "газета", "'Times New Roman', serif",
          "'Arial Narrow', sans-serif"),
    Fonts("Ledger", "Arsenal", "газета", "Georgia, serif", weights="400"),
    Fonts("Cormorant Garamond", "Manrope", "люкс", "Garamond, serif"),
    Fonts("Prata", "Montserrat", "люкс", "Didot, serif", weights="400"),
    Fonts("Poiret One", "Jost", "люкс", "'Futura', sans-serif", weights="400"),
    Fonts("Oranienbaum", "Tenor Sans", "люкс", "Didot, serif", weights="400"),
    Fonts("Train One", "Golos Text", "ретро", "sans-serif", weights="400"),
    Fonts("Pattaya", "Montserrat", "ретро", "cursive", weights="400"),
    Fonts("Oi", "Onest", "ретро", "'Arial Black', sans-serif", weights="400"),
    Fonts("Comfortaa", "Nunito", "мягкое", "'Varela Round', sans-serif"),
    Fonts("Shantell Sans", "Golos Text", "мягкое", "'Comic Sans MS', sans-serif"),
    Fonts("Pangolin", "Nunito", "игровое", "'Comic Sans MS', sans-serif",
          weights="400"),
    Fonts("Rampart One", "Nunito", "игровое", "'Arial Black', sans-serif",
          weights="400"),
    Fonts("Kablammo", "Rubik", "игровое", "fantasy", weights="400"),

    Fonts("Old Standard TT", "PT Serif", "газета", "'Times New Roman', serif",
          "Georgia, serif"),
    Fonts("Oranienbaum", "Spectral", "люкс", "Didot, serif", "Georgia, serif",
          weights="400"),
    Fonts("Jost", "Jost", "гротеск", "'Futura', sans-serif"),
    Fonts("Podkova", "Jura", "слэб", "'Rockwell', serif"),
    Fonts("Rubik Mono One", "Martian Mono", "кибер", "'Courier New', monospace",
          "monospace", weights="400"),
    Fonts("Amatic SC", "Caveat", "зин", "cursive", "cursive"),
    Fonts("Lora", "Roboto Mono", "антиква", "Georgia, serif", "monospace"),
    Fonts("Arsenal", "Arsenal", "строгое", "'Segoe UI', sans-serif"),
    Fonts("Noto Serif Display", "Source Serif 4", "люкс", "Didot, serif",
          "Georgia, serif"),
    Fonts("Literata", "Commissioner", "антиква", "Georgia, serif"),
)

MOTION = (
    ('Static', 'Keep only hover states with .h-line and .h-spot'),
    ('Editorial cascade', 'Stagger .rv by column from left to right and use .rv-blur on headings'),
    ('Opposing entrances', 'Use .rv-left on even blocks and .rv-right on odd blocks'),
    ('Numbers', 'Apply .rv-scale to key figures and data-count or data-odometer to values'),
    ('Scroll', 'Tie changes to scroll position with data-scrub and data-scroll-anim'),
    ('Kinetic type', 'Use data-scramble for the headline and @keyframes marquee across the screen'),
    ('Depth', 'Apply data-parallax to background and decoration and keep the foreground still'),
    ('Sequence', 'Build the explanation step by step with data-sequence'),
)

ATMOSPHERE = (".glow", ".glow-duo", ".glow-corner", ".bg-grid", ".bg-dots",
              ".bg-mesh", ".bg-drift", ".vignette", ".fade-bottom",
              ".line-fade", ".border-glow", "plain background")

MOVES = (
    "Set a section number at 20–30vw in the margin, slightly darker than the background",
    "Place a vertical heading at left with writing-mode: vertical-rl and body text on its right",
    "Give the first paragraph a drop cap in the accent color with initial-letter: 3",
    "Extend one block beyond the grid by a third of its width",
    "Separate sections with a full-width band holding one large phrase",
    "Invert the palette for exactly one screen",
    "Align each margin note with its paragraph",
    "Fill the key word with a background image or gradient using background-clip: text",
    "Run a thin accent line through every screen to connect the sections",
    "Present the comparison in a table with large numbers",
    "Cut images and labels on the diagonal with clip-path",
    "Combine two font styles and two sizes into a single headline",
    "Add a printed texture with SVG feTurbulence at 5–8% opacity",
    "Fill one screen with a single quotation and keep supporting text small",
    "Separate sections with a marquee",
    "Plot the data over a dotted grid or graph paper",
)

BANS = (
    "three cards in a row",
    "centering every element",
    "spaced uppercase captions above every block",
    "numbering every section 01 / 02 / 03",
    "shadows on every block",
    "a violet-to-blue gradient",
    "emoji in headings",
    "sliding every element in from below",
    "an icon above every item",
    "rounding every corner",
    "gradient pill buttons",
    "a dark background with one orange accent",
)
