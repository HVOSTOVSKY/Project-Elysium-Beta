"""Steam web lookups. An unavailable source returns None and preserves its cache."""
import json
import os
import re
from datetime import datetime, timedelta, timezone
from html import unescape
from html.parser import HTMLParser
from http.client import HTTPException
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from gamesmith import steam
from gamesmith.steam_account import owned_url

STORE = 'https://store.steampowered.com'
API = 'https://api.steampowered.com'
COMMUNITY = 'https://steamcommunity.com'
GIVEAWAYS = 'https://www.gamerpower.com/api/giveaways?platform=steam&type=game'
ENDFIELD = 'https://endfield.gryphline.com/en-us/news'
ENDFIELD_ID = '4732690'
_LINK_HOSTS = {'store.steampowered.com', 'steamcommunity.com', 'www.gamerpower.com', 'endfield.gryphline.com'}


def _fetch(url):
    request = Request(url, headers={'User-Agent': 'GameSmith/1.0', 'Accept-Language': 'en-US'})
    try:
        with urlopen(request, timeout=5) as response:
            raw = response.read(4_000_001)
        if len(raw) <= 4_000_000:
            return raw.decode('utf-8', 'replace')
    except (OSError, ValueError, HTTPException):
        pass
    return None


def _json(url):
    try:
        return json.loads(_fetch(url) or '')
    except (ValueError, RecursionError):
        return None


def _xml(url):
    raw = _fetch(url)
    if raw is None or '<!DOCTYPE' in raw.upper():
        return None
    try:
        return ElementTree.fromstring(raw)
    except ElementTree.ParseError:
        return None


def _get(value, key, fallback=None):
    return value.get(key, fallback) if isinstance(value, dict) else fallback


def _rows(value):
    return (item for item in value if isinstance(item, dict)) if isinstance(value, list) else ()


def _integer(value):
    return value if type(value) is int and 0 <= value < 10**12 else 0


def region():

    value = os.environ.get('GAMESMITH_STEAM_COUNTRY', '').strip().lower()
    if not value:
        try:
            from gamesmith import library
            value = str(library.load()['settings'].get('steam_country') or '').lower()
        except (OSError, ValueError, KeyError):
            value = ''
    return value if re.fullmatch(r'[a-z]{2}', value) else ''


def _store(path, **kwargs):
    if cc := region():
        kwargs['cc'] = cc
    return f'{STORE}{path}?{urlencode(kwargs)}'


def store_url(appid):
    return f'{STORE}/app/{appid}/' if steam.app_id(appid) else ''


def allowed_url(value):
    if not isinstance(value, str) or len(value) > 500 or any(ord(c) < 33 for c in value):
        return ''
    try:
        url = urlsplit(value)
        if url.scheme == 'https' and url.netloc in _LINK_HOSTS:
            return value
    except ValueError:
        pass
    return ''


def profile(steamid):
    doc = _xml(f'{COMMUNITY}/profiles/{steamid}?xml=1')
    if doc is None or doc.tag != 'profile':
        return None
    current = steam.app_id(doc.findtext('inGameInfo/gameID'))
    if not current:
        link = allowed_url(doc.findtext('inGameInfo/gameLink'))
        match = re.search(r'/(?:app|games)/([0-9]+)(?:/|$)', link)
        current = steam.app_id(match[1]) if match else ''
    return {'name': (doc.findtext('steamID') or '').strip()[:100],
            'current': current,
            'current_name': (doc.findtext('inGameInfo/gameName') or '').strip()[:160] if current else '',
            'visibility': (doc.findtext('visibilityState') or '')[:1]}


def owned(steamid):
    if url := owned_url(steamid):
        result = _get(_json(url), 'response')
        if _get(result, 'game_count') is not None:
            return [{'appid': aid, 'name': str(r.get('name', ''))[:160],
                     'minutes': _integer(r.get('playtime_forever'))}
                    for r in _rows(result.get('games')) if (aid := steam.app_id(r.get('appid')))]
    doc = _xml(f'{COMMUNITY}/profiles/{steamid}/games?tab=all&xml=1')
    if doc is None or doc.tag != 'gamesList' or doc.find('games') is None:
        return None
    return [{'appid': aid, 'name': (r.findtext('name') or '')[:160], 'minutes': 0}
            for r in doc.findall('./games/game') if (aid := steam.app_id(r.findtext('appID')))]


def wishlist(steamid):
    result = _get(_get(_json(f'{API}/IWishlistService/GetWishlist/v1/?steamid={steamid}'), 'response'),
                  'items')
    if not isinstance(result, list):
        return None
    return [aid for r in _rows(result) if (aid := steam.app_id(r.get('appid')))]


def _price(row):
    full, now, percent = (_integer(_get(row, key)) for key in ('original_price', 'final_price', 'discount_percent'))
    curr = _get(row, 'currency', '')
    if full <= now or not 1 <= percent <= 100 or not isinstance(curr, str) or not re.fullmatch(r'[A-Z]{3}', curr):
        return None
    return {'discount': percent, 'price': now, 'full_price': full, 'currency': curr,
            'formatted_price': str(_get(row, 'final_formatted', ''))[:50],
            'deadline': _integer(_get(row, 'discount_expiration'))}


def specials():
    result = _get(_get(_json(_store('/api/featuredcategories/', l='english')), 'specials'), 'items')
    if not isinstance(result, list):
        return None
    return [dict(price, appid=aid, name=name[:160], url=store_url(aid))
            for row in _rows(result) if (aid := steam.app_id(row.get('id')))
            and isinstance(name := row.get('name'), str) and name.strip()
            and row.get('type') == 0 and (price := _price(row))]


def prices(ids):
    result = _json(_store('/api/appdetails', appids=','.join(ids), filters='price_overview', l='english'))
    if not isinstance(result, dict) or not all(aid in result for aid in ids):
        return None
    offers = {}
    for aid, item in result.items():
        raw = _get(_get(item, 'data'), 'price_overview')
        if isinstance(raw, dict):
            price = _price(dict(raw, original_price=raw.get('initial'), final_price=raw.get('final')))
            if price:
                offers[aid] = price
    return offers


def names(ids):
    return {} if not ids else {
        aid: str(_get(_get(_get(_json(_store('/api/appdetails', appids=aid, filters='basic', l='english')),
                               aid), 'data'), 'name', ''))[:160]
        for aid in ids
    }


def _art(url, appid):
    if not isinstance(url, str) or not re.fullmatch(
        rf'https://(?:shared|cdn)\.(?:akamai|cloudflare|fastly)\.steamstatic\.com/'
        rf'(?:store_item_assets/)?steam/apps/{appid}/(?:[a-f0-9]+/)?'
        r'(?:library_hero|page_bg_raw|header)\.jpg(?:\?t=[0-9]+)?', url
    ):
        return None
    try:
        with urlopen(Request(url, headers={'User-Agent': 'GameSmith/1.0'}), timeout=5) as response:
            image = response.read(2_000_001)
        return image if len(image) <= 2_000_000 and image.startswith(b'\xff\xd8\xff') else None
    except (OSError, ValueError, HTTPException):
        return None


def cover(appid):
    from gamesmith import steam_account

    if not steam.app_id(appid):
        return None
    if selected := steam_account.account():
        metadata = steam_account.metadata(selected[0], {appid})
        if hero := metadata.get(appid, {}).get('hero'):
            url = f'https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/{appid}/{hero}'
            if art := _art(url, appid):
                return art
    data = _get(_get(_json(_store('/api/appdetails', appids=appid, filters='basic,background', l='english')),
                     appid), 'data')
    return _art(_get(data, 'background_raw'), appid) or _art(_get(data, 'header_image'), appid)


class _Content(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip = False

    def handle_starttag(self, name, attrs):
        if name in ('script', 'style'):
            self.skip = True
        elif name in ('br', 'p', 'div', 'li'):
            self.parts.append('\n')

    def handle_endtag(self, name):
        if name in ('script', 'style'):
            self.skip = False

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


_MEDIA = re.compile(r'\[(img|previewyoutube|video)\b[^\]]*\].*?\[/\1\]', re.I | re.S)
_TAGS = re.compile(r'\[(?:/?(?:h[1-6]|p|b|i|u|s|strike|list|olist|table|tr|td|th|url|code|quote|'
                   r'spoiler|noparse|hr|img|video|previewyoutube|carousel|dynamiclink|expand|'
                   r'emoticon)\b|\*)(?:[= ][^\]]*)?\]', re.I)


def plain(raw):
    raw = _TAGS.sub(' ', _MEDIA.sub(' ', unescape(str(raw or ''))))
    parser = _Content()
    parser.feed(raw)
    return ' '.join(''.join(parser.parts).split())


_CODE = re.compile(
    r'(?i:(?:redemption|redeem|gift|promo(?:tional)?|exchange|bonus)\s+codes?|код\s+активации|промокод)'
    r'\s*[:：=–-]?\s*["“`«]?\s*([A-Z0-9][A-Z0-9_-]{4,31})(?![\w-])'
)


def promo_codes(raw):
    return list(dict.fromkeys(_CODE.findall(plain(raw))))[:10]


def has_bonus(title, contents):
    return bool(re.search(
        r'\b(?:gift of gratitude|distribution period|claim rewards|milestone rewards|giveaway|login rewards)\b',
        title + ' ' + contents, re.I
    ))


def news(appid, name):
    endpoint = f'{API}/ISteamNews/GetNewsForApp/v2/?'
    result = _get(_get(_json(endpoint + urlencode({'appid': appid, 'count': 8, 'maxlength': 0,
                   'feeds': 'steam_community_announcements'})), 'appnews'), 'newsitems')
    if not isinstance(result, list):
        return None
    out = []
    for row in _rows(result):
        gid = row.get('gid')
        if not isinstance(gid, str) or not re.fullmatch(r'[0-9]{1,22}', gid) \
                or row.get('feedname') != 'steam_community_announcements':
            continue
        title, body = plain(row.get('title'))[:190], plain(row.get('contents'))
        if title:
            out.append({'appid': appid, 'name': name, 'title': title, 'summary': body[:520],
                        'published': _integer(row.get('date')), 'codes': promo_codes(body),
                        'url': f'{STORE}/news/app/{appid}/view/{gid}', 'id': gid,
                        'bonus': has_bonus(title, body)})
    return out


def endfield_ids():
    raw = _fetch(ENDFIELD)
    if raw is None:
        return None
    ids = re.findall(r'\\"cid\\":\\"([0-9]{1,12})\\"', raw)
    return list(dict.fromkeys(ids))[:8] or None


def endfield_news(article_id):
    url = f'{ENDFIELD}/{article_id}'
    raw = _fetch(url)
    if raw is None:
        return None
    title = re.search(r'<h1[^>]+NoticeDetail_title[^>]*>(.*?)</h1>', raw, re.S)
    date = re.search(r'NoticeDetail_date[^>]*>([0-9-]+ [0-9:]+)</span>', raw)
    content = re.search(r'NoticeDetail_content__[\w-]+">(.+?)</div>', raw, re.S)
    if not title or not date or not content:
        return None
    try:
        when = datetime.strptime(date[1], '%Y-%m-%d %H:%M').replace(tzinfo=timezone(timedelta(hours=8)))
    except ValueError:
        return None
    heading, body = plain(title[1])[:190], plain(content[1])
    return {'appid': ENDFIELD_ID, 'name': 'Arknights: Endfield', 'title': heading, 'summary': body[:520],
            'published': int(when.timestamp()), 'codes': promo_codes(body), 'id': f'gryphline:{article_id}',
            'url': url, 'bonus': has_bonus(heading, body)}


def _title_key(title):
    return ' '.join(title.casefold().split())


def app_from_url(url):
    link = allowed_url(url)
    entry = urlsplit(link)
    if entry.hostname != 'store.steampowered.com':
        return ''
    match = re.match(r'/app/([0-9]+)(?:/|$)', entry.path)
    return steam.app_id(match[1]) if match else ''


def exact_app(name):
    if not name.strip():
        return ''
    raw = _fetch(_store('/search/suggest', term=name[:160], f='games', cc='US', l='english'))
    if raw is None:
        return None
    matches = {aid for link, result in re.findall(
        r'<a\b[^>]*\bhref="([^"]+)"[^>]*>\s*<div class="match_name">(.*?)</div>', raw, re.S
    ) if _title_key(plain(result)) == _title_key(name) and (aid := app_from_url(unescape(link)))}
    return next(iter(matches)) if len(matches) == 1 else ''


class _PurchaseBoxes(HTMLParser):
    def __init__(self):
        super().__init__()
        self.depth = 0
        self.box = None
        self.boxes = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get('class') or '').split()
        if tag == 'div' and not self.depth and 'game_area_purchase_game' in classes:
            self.box = {'zero': False, 'text': [], 'title': []}
            self.in_title = False
            self.depth = 1
        elif self.depth:
            if tag == 'div':
                self.depth += 1
            if tag in ('h1', 'h2'):
                self.in_title = True
            if 'discount_final_price' in classes and attrs.get('data-price-final') == '0':
                self.box['zero'] = True

    def handle_endtag(self, tag):
        if not self.depth:
            return
        if tag in ('h1', 'h2'):
            self.in_title = False
        if tag == 'div':
            self.depth -= 1
            if not self.depth:
                self.boxes.append(self.box)
                self.box = None

    def handle_data(self, data):
        if self.depth:
            self.box['text'].append(data)
            if self.in_title:
                self.box['title'].append(data)


def free_to_keep(html, title=''):
    parser = _PurchaseBoxes()
    parser.feed(html)
    for box in parser.boxes:
        text = ' '.join(box['text'])
        heading = _title_key(' '.join(box['title']))
        if title and heading not in {_title_key(f'{verb} {title}') for verb in ('get', 'buy')}:
            continue
        if (box['zero'] and re.search(r'(?:-|−)\s*100\s*%', text)
                and re.search(r'\bfree to keep\s+(?:when|if|before|until|forever)\b', text, re.I)):
            return True
    return False


class _FreeSearch(HTMLParser):
    def __init__(self):
        super().__init__()
        self.apps = []
        self.current = ''

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'a':
            self.current = steam.app_id(attrs.get('data-ds-appid'))
        if self.current and attrs.get('data-discount') == '100':
            self.apps.append(self.current)

    def handle_endtag(self, tag):
        if tag == 'a':
            self.current = ''

    def handle_data(self, data):
        if self.current and data.strip() == '-100%':
            self.apps.append(self.current)


def free_candidates():
    result = _json(_store('/search/results/', maxprice='free', specials=1, infinite=1,
                         count=50, l='english', ignore_preferences=1))
    html = _get(result, 'results_html')
    if not isinstance(html, str):
        return None
    parser = _FreeSearch()
    parser.feed(html)
    return list(dict.fromkeys(parser.apps))


def verify_free(aid):
    aid = steam.app_id(aid)
    if not aid:
        return None
    html = _fetch(_store(f'/app/{aid}/', l='english'))
    if html is None:
        return None
    canonical = re.search(r'<link\s+rel="canonical"\s+href="([^"]+)"', html, re.I)
    if not canonical or app_from_url(unescape(canonical[1])) != aid:
        return None
    match = re.search(r'<div\s+id="appHubAppName"[^>]*>(.*?)</div>', html, re.I | re.S)
    if not match:
        return None
    title = plain(match[1])
    if not free_to_keep(html, title):
        return False
    return {'appid': aid, 'name': title[:160], 'url': store_url(aid),
            'source': 'Steam', 'confirmed': True}


def giveaways():
    data = _json(GIVEAWAYS)
    if not isinstance(data, list):
        return None
    return [{'name': plain(row.get('title'))[:160], 'url': url, 'source': 'GamerPower',
             'id': str(row['id']), 'confirmed': False, 'ends': str(row.get('end_date', ''))[:40]}
            for row in _rows(data) if row.get('status') == 'Active' and type(row.get('id')) is int
            and row.get('title') and (url := allowed_url(row.get('open_giveaway_url')))]
