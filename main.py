import asyncio
import os
import html as html_lib
import json
import re
import time
from pathlib import Path
from urllib.parse import quote, unquote

from bs4 import BeautifulSoup
from curl_cffi.requests import AsyncSession
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, StreamingResponse

app = FastAPI(title="Username Scheme Scanner")

# --- access settings (set these as Environment Variables in Render; both are optional) ---
# ALLOWED_ORIGINS: comma-separated sites allowed to call /scan from a browser, e.g. https://myapp.lovable.app
#                  (default "*" = any site)
# API_KEY:         if set, /scan needs this key as header "x-api-key" or query "?key=..."
ALLOWED_ORIGINS = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "*").split(",") if o.strip()]
API_KEY = os.getenv("API_KEY", "")
app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_methods=["GET"], allow_headers=["*"])

# ---------------------------------------------------------------- settings
BASE_DIR = Path(__file__).parent
SCHEMES_FILE = BASE_DIR / "schemes.json"   # your big file (optional)
SCHEMES_DIR = BASE_DIR / "schemes"         # drop one .json per site in here
CONCURRENCY = 20                           # parallel requests
TIMEOUT = 12                               # seconds per request
IMPERSONATE = "chrome"                     # curl_cffi TLS fingerprint

# "Test set" checkbox in the UI scans only these (keys must match scheme names)
TEST_SITES = [
 "mastodon.social",
    "gitlab.torproject.org",
    "fosstodon.org",
    "audius.co",
    "learn.microsoft.com",
    "infosec.exchange",
    "techhub.social",
    "mas.to",
    "c.im",
    "pawoo.net",
    "chaos.social",
    "geoguessr.com",
    "netlify.com",
    "vrchat.com",
    "cockroachlabs.com",
    "atlassian.com",
    "fastly.com",
    "frame.work",
    "grafana.com",
    "jenkins.io",
    "monzo.com",
    "ovhcloud.com",
    "perplexity.ai",
    "shopify.dev",
    "trading212.com",
    "kde.org",
    "rubyonrails.org"
    "fool.com",
    "flightaware.com",
    "supermarket.chef.io",
    "www.camsoda.com",
    "beacons.ai",
    "betalist.com",
    "coda.io",
    "cosmos.so",
    "hachyderm.io",
    "listenbrainz.org",
    "bearblog.dev",
    "gamejolt.com",
    "wordpress.com",
    "mixcloud.com",
    "gitee.com",
    "fansly.com",
    "hearthis.at",
    "codeforces.com",
    "neocities.org",
    "are.na",
    "kick.com",
    "swapd.co",
    "codeberg.org",
    "itaku.ee",
    "tistory.com",
    "zenn.dev",
    "note.com",
    "hackerrank.com",
    "coderwall.com",
    "ktsu.io",
    "sketchfab.com",
    "picarto.tv",
    "stocktwits.com",
    "flipboard.com",
    "news.ycombinator.com",
    "credly.com",
    "hatenablog.com",
    "medium.com",
    "depop.com",
    "soundcloud.com",
    "dribbble.com",
    "sharechat.com",
    "hellopoetry.com",
    "vero.co",
    "domestika.org",
    "tango.me",
    "wear.jp",
    "teepublic.com",
    "creativemarket.com",
    "artbreeder.com",
    "clapperapp.com",
    "ultimate-guitar.com",
    "beatsaver.com",
    "qiita.com",
    "mozilla.org",
    "lemmy.ml",
    "vine.co",
    "discords.com",
    "mixlr.com",
    "pollev.com",
    "sports-tracker.com",
    "warframe.market",
    "sooplive.co.kr",
    "topcoder.com",
    "hex.pm",
    "bulbapedia.bulbagarden.net",
    "openlibrary.org",
    "webtoons.com",
    "community.openai.com",
    "bubble.io",
    "meta.discourse.org",
    "pytorch.org",
    "obsidian.md",
    "cursor.com",
    "brave.app",
    "rust-lang.org",
    "python.org",
    "nixos.org",
    "godotengine.org",
    "blender.org",
    "kubernetes.io",
    "julialang.org",
    "auth0.com",
    "letsencrypt.org",
    "endeavouros.com",
    "fedoraproject.org",
    "ubuntu.com",
    "streamlit.io",
    "monkeytype.com",
    "boosty.to",
    "diigo.com",
    "picsart.com",
    "mojang.com",
    "zora.engineering",
    "whop.com",
    "cara.app",
    "wanderlog.com",
    "behance.net",
    "hackster.io",
    "wikidot.com",
    "aryion.com",
    "giantbomb.com",
    "direct.me",
    "backstage.com",
    "traktrain.com",
    "kattis.com",
    "padlet.com",
    "vocal.media",
    "solo.to",
    "ko-fi.com",
    "fiverr.com",
    "bio.site",
    "typeracer.com",
    "danbooru.donmai.us",
    "anaconda.org",
    "gravatar.com",
    "dev.to",
    "streamelements.com",
    "speedrun.com",
    "sleeper.app",
    "rubygems.org",
    "podbean.com",
    "ameblo.jp",
    "freelancehunt.com",
    "passes.com",
    "gitbook.io",
    "mix.com",
    "cssbattle.dev",
    "link.me",
    "hackernoon.com",
    "bible.com",
    "platzi.com",
    "vgen.co",
    "udio.com",
    "twitch.tv",
    "hey.xyz",
    "github.com",
    "roblox.com",
    "etsy.com",
    "bsky.app",
    "minds.com",
    "substack.com",
    "civitai.com",
    "artstation.com",
    "chess.com",
    "biggerpockets.com",
    "rive.app",
    "gofundme.com",
    "daily.dev",
    "dailykos.com",
    "liberapay.com",
    "wakatime.com",
    "codesandbox.io",
    "forum.cfx.re",
    "ch.tetr.io",
    "nationstates.net",
    "leetcode.com",
    "sourceforge.net",
    "tryhackme.com",
    "lyricstranslate.com",
    "kwork.ru",
    "community.spline.design",
    "calendly.com",
    "linktr.ee",
    "freelance.ru",
    "codecademy.com",
    "paypal.com",
    "fishbrain.com",
    "my.mail.ru",
    "themoviedb.org",
    "qbn.com",
    "flickr.com",
    "patched.to",
    "digitalocean.com",
    "polymarket.com",
    "myanimelist.net",
    "lichess.org",
    "v2ex.com",
    "forum.sublimetext.com",
    "codewars.com",
    "modrinth.com",
    "lemmy.world",
    "cryptohack.org",
    "stats.fm",
    "en.wikipedia.org",
    "zepeto.me",
    "9gag.com",
    "poe.com",
    "aparat.com",
    "webtoons.com",
    "medal.tv",
    "clubhouse.com",
    "musicboard.app",
    "lemon8-app.com",
    "guns.lol",
    "bandlab.com",
    "w3spaces.com",
    "fandom.com",
    "whatnot.com",
    "fotka.com",
    "poshmark.com",
    "coddy.tech",
    "geeksforgeeks.org",
    "myminifactory.com",
    "pi.fyi",
    "redbubble.com",
    "about.me",
    "plurk.com",
    "justpaste.it",
    "community.spotify.com",
    "pexels.com",
]

# Strong Cloudflare challenge-page markers (not the harmless injected scripts)
CF_MARKERS = (
    "just a moment...",
    "cf-browser-verification",
    "attention required! | cloudflare",
    "enable javascript and cookies to continue",
    "_cf_chl_opt",
)


# ---------------------------------------------------------------- scheme loading
def _parse_fragment(text: str) -> dict:
    """Accepts a full JSON object OR a pasted fragment like  "site.com": {...}"""
    text = text.strip()
    try:
        obj = json.loads(text)
    except json.JSONDecodeError as first_error:
        if text.startswith("{"):
            raise first_error  # a full object that is broken: show the REAL error
        obj = json.loads("{" + text.rstrip().rstrip(",") + "}")
    if not isinstance(obj, dict):
        raise ValueError("top level is not a JSON object")
    return obj


def load_schemes() -> tuple[dict, list[str]]:
    """Returns (schemes, warnings). Never raises on a bad file."""
    schemes: dict = {}
    warnings: list[str] = []
    sources = []
    if SCHEMES_FILE.exists():
        sources.append(SCHEMES_FILE)
    if SCHEMES_DIR.is_dir():
        sources.extend(sorted(SCHEMES_DIR.glob("*.json")))

    for path in sources:
        try:
            obj = _parse_fragment(path.read_text(encoding="utf-8"))
        except Exception as e:
            warnings.append(f"{path.name}: could not parse ({e})")
            continue
        # a bare block with no site name -> use the file name as the site key
        if isinstance(obj.get("fields"), dict):
            obj = {path.stem: obj}
        for site, scheme in obj.items():
            problem = validate_scheme(scheme)
            if problem:
                warnings.append(f"{site} ({path.name}): {problem}")
                scheme = dict(scheme) if isinstance(scheme, dict) else {}
                scheme["_problem"] = problem
            schemes[site] = scheme
    return schemes, warnings


def validate_scheme(scheme) -> str | None:
    if not isinstance(scheme, dict):
        return "scheme is not an object"
    if not isinstance(scheme.get("fields"), dict) or not scheme["fields"]:
        return "missing 'fields'"
    tpl = scheme.get("url_template")
    if not tpl:
        return "no url_template (site skipped)"
    if "{username}" not in tpl:
        return "url_template has no {username} (site skipped)"
    if not re.match(r"^https?://(?:\{username\}\.)?[^/{]+/", tpl):
        return "url_template has no '/' after the domain, looks truncated (site skipped)"
    ptpl = scheme.get("profile_url_template")
    if ptpl and "{username}" not in ptpl:
        return "profile_url_template has no {username} (site skipped)"
    for name, rule in scheme["fields"].items():
        if rule.get("type") not in ("meta", "regex", "json_script", "js_var"):
            return f"field '{name}' has unknown type '{rule.get('type')}'"
    return None


def usable(scheme) -> bool:
    return isinstance(scheme, dict) and "_problem" not in scheme and not validate_scheme(scheme)


# ---------------------------------------------------------------- extraction
def get_nested_value(data, path: str):
    current = data
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            return None
    return current


def extract_js_var(html: str, var_name: str) -> dict:
    pattern = r"(?:var|let|const|window\.)\s*" + re.escape(var_name) + r"\s*=\s*\{"
    match = re.search(pattern, html)
    if not match:
        return {}
    try:
        obj, _ = json.JSONDecoder().raw_decode(html[match.end() - 1:])
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def unescape_json_string(val: str) -> str:
    """Turn JSON escapes (\\" \\/ \\n \\u00e9) from a regex capture into real characters."""
    if "\\" not in val:
        return val
    try:
        return json.loads('"' + val + '"')
    except Exception:
        return val.replace("\\/", "/")


def strip_html(val: str) -> str:
    """HTML snippet -> plain text. Paragraph/br ends become line breaks."""
    val = re.sub(r"(?i)</p>|<br\s*/?>", "\n", val)
    val = re.sub(r"<[^>]+>", "", val)
    val = html_lib.unescape(val)
    lines = [ln.strip() for ln in val.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def extract_fields(scheme: dict, html: str, unescaped: str) -> dict:
    out: dict = {}
    soup = None
    scripts: dict = {}
    js_vars: dict = {}

    for field, rule in scheme["fields"].items():
        try:
            t = rule["type"]
            val = None
            if t == "meta":
                if soup is None:
                    soup = BeautifulSoup(html, "html.parser")
                tag = soup.find("meta", attrs={rule["attr"]: rule["key"]})
                val = tag["content"].strip() if tag and tag.get("content") else None

            elif t == "regex":
                m = re.search(rule["pattern"], unescaped)
                if m and m.lastindex:
                    val = unescape_json_string(m.group(1).strip())

            elif t == "json_script":
                if soup is None:
                    soup = BeautifulSoup(html, "html.parser")
                key = rule.get("script_id") or rule.get("script_prefix", "")
                if key not in scripts:
                    if "script_id" in rule:
                        tag = soup.find("script", attrs={"id": rule["script_id"]})
                    else:
                        tag = soup.find("script", attrs={"id": re.compile("^" + re.escape(rule["script_prefix"]))})
                    try:
                        scripts[key] = json.loads(tag.string) if tag and tag.string else {}
                    except Exception:
                        scripts[key] = {}
                val = get_nested_value(scripts[key], rule["path"])

            elif t == "js_var":
                name = rule["var_name"]
                if name not in js_vars:
                    js_vars[name] = extract_js_var(html, name)
                val = get_nested_value(js_vars[name], rule["path"])

            if rule.get("strip_html") and isinstance(val, str):
                val = strip_html(val)

            if val not in (None, "", [], {}):
                out[field] = val
        except Exception:
            continue  # one bad rule never kills the site
    return out


# ---------------------------------------------------------------- checking
def build_url(template: str, username: str) -> str:
    return template.replace("{username}", quote(username, safe="")).replace("|", "%7C")


def detect_block(status: int, body_lower: str, headers: dict) -> str | None:
    is_cf = (
        headers.get("server", "").lower().startswith("cloudflare")
        or "cf-ray" in headers
        or "cf-mitigated" in headers
    )
    marker = any(m in body_lower for m in CF_MARKERS)
    if headers.get("cf-mitigated") == "challenge" or marker:
        return "cloudflare_challenge"
    if status in (403, 429, 503) and is_cf:
        return f"cloudflare_block_{status}"
    if status == 429:
        return "rate_limited_429"
    if status == 403:
        return "http_403_blocked (IP or TLS fingerprint)"
    if status == 503:
        return "http_503"
    return None


async def check_site(session, sem, site: str, scheme: dict, username: str) -> dict:
    url = build_url(scheme["url_template"], username)
    profile_url = build_url(scheme["profile_url_template"], username) if scheme.get("profile_url_template") else url
    base = {"site": site, "url": url, "profile_url": profile_url}
    try:
        async with sem:
            r = await session.get(
                url,
                timeout=TIMEOUT,
                allow_redirects=True,
                headers={"Accept": "application/json, text/html;q=0.9, */*;q=0.8"},
            )
        status = r.status_code
        body = r.content.decode("utf-8", errors="ignore")
        headers = {k.lower(): v for k, v in r.headers.items()}
        final_url = str(getattr(r, "url", url) or url)
    except Exception as e:
        if "resolve host" in str(e).lower():  # {username}.site.com does not exist
            return {**base, "status": "not_found", "reason": "no such host (subdomain does not exist)"}
        return {**base, "status": "error", "reason": f"{type(e).__name__}: {str(e)[:120]}"}

    unescaped = html_lib.unescape(body)
    must = scheme.get("must_contain")
    has_must = (not must) or must in body or must in unescaped
    has_absent = any(a in body or a in unescaped for a in scheme.get("absence_strs", []))
    if scheme.get("check_type", "status_code") == "status_code":
        status_ok = 200 <= status < 300
    else:
        status_ok = status < 400

    # redirected somewhere that no longer contains the username = soft 404 (e.g. bounced to homepage)
    uname = username.lower()
    redirected_away = (
        final_url != url
        and uname not in final_url.lower()
        and uname not in unquote(final_url).lower()
        and not scheme.get("allow_redirect")   # set true for sites that redirect /name -> /user/show/123-name
    )

    if has_must and not has_absent and status_ok and not redirected_away:
        fields = await asyncio.to_thread(extract_fields, scheme, body, unescaped)
        vf = scheme.get("verify_field")
        if vf:  # the page must report the same username we searched for
            got = str(fields.get(vf, "")).lstrip("@").lower()
            if got != uname.lstrip("@"):
                return {**base, "status": "not_found", "http": status,
                        "reason": f"verify_field '{vf}' did not match ({got or 'empty'})"}
        if fields:
            return {**base, "status": "hit", "http": status, "fields": fields}
        return {**base, "status": "found_no_metadata", "http": status,
                "reason": "profile exists but no field matched, check the scheme"}

    reason = detect_block(status, body.lower(), headers)
    if redirected_away and not reason:
        return {**base, "status": "not_found", "http": status, "reason": f"redirected away to {final_url}"}
    if reason:
        return {**base, "status": "blocked", "http": status, "reason": reason}
    return {**base, "status": "not_found", "http": status}


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.get("/scan")
async def scan(request: Request, username: str = Query(..., min_length=1, max_length=64),
               test: bool = True, sites: str = "", key: str = ""):
    if API_KEY and API_KEY not in (key, request.headers.get("x-api-key", "")):
        raise HTTPException(status_code=401, detail="missing or wrong API key")
    schemes, warnings = load_schemes()
    username = username.strip()

    if sites.strip():
        wanted = [s.strip() for s in sites.split(",") if s.strip()]
    elif test:
        wanted = TEST_SITES
    else:
        wanted = list(schemes)

    missing = [s for s in wanted if s not in schemes]
    skipped = [s for s in wanted if s in schemes and not usable(schemes[s])]
    run = [s for s in wanted if s in schemes and usable(schemes[s])]

    async def gen():
        t0 = time.time()
        yield sse("start", {"total": len(run), "skipped": skipped,
                            "unknown_sites": missing, "warnings": warnings})
        sem = asyncio.Semaphore(CONCURRENCY)
        tasks = []
        try:
            async with AsyncSession(impersonate=IMPERSONATE) as session:
                tasks = [asyncio.create_task(check_site(session, sem, s, schemes[s], username)) for s in run]
                for fut in asyncio.as_completed(tasks):
                    res = await fut
                    yield sse(res["status"], res)
            yield sse("done", {"seconds": round(time.time() - t0, 1)})
        finally:
            for t in tasks:
                t.cancel()

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/schemes")
def schemes_status():
    schemes, warnings = load_schemes()
    return {
        "loaded": len(schemes),
        "usable": sum(usable(s) for s in schemes.values()),
        "warnings": warnings,
        "test_sites": {s: (s in schemes and usable(schemes[s])) for s in TEST_SITES},
    }


# ---------------------------------------------------------------- UI
INDEX_HTML = """<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Username Scanner</title>
<style>
body{font-family:system-ui,sans-serif;max-width:860px;margin:24px auto;padding:0 14px;background:#0f1115;color:#e6e6e6}
input[type=text]{padding:8px;border-radius:6px;border:1px solid #333;background:#1a1d24;color:#eee}
button{padding:8px 16px;border:0;border-radius:6px;background:#3b82f6;color:#fff;cursor:pointer}
.card{background:#1a1d24;border:1px solid #2a2f3a;border-radius:8px;padding:10px 14px;margin:10px 0}
.card h3{margin:0 0 6px;font-size:16px}.card a{color:#7db3ff;word-break:break-all;font-size:12px}
table{border-collapse:collapse;width:100%;margin-top:6px}td{border-top:1px solid #2a2f3a;padding:4px 6px;font-size:13px;vertical-align:top;word-break:break-word;white-space:pre-wrap}
td:first-child{color:#9aa4b5;white-space:nowrap;width:1%}
.muted{color:#8a93a3;font-size:13px}.warn{color:#f0b429;font-size:13px}
details{margin:10px 0}summary{cursor:pointer;color:#9aa4b5}
</style></head><body>
<h2>Username Scanner</h2>
<div>
 <input id="u" type="text" placeholder="username" size="24">
 <button onclick="go()">Scan</button>
 <label class="muted"><input id="test" type="checkbox" checked> test set only</label>
 <input id="sites" type="text" placeholder="or specific sites: a.com,b.com" size="28">
</div>
<p id="stat" class="muted"></p><div id="warns" class="warn"></div>
<h3>Hits</h3><div id="hits"></div>
<details><summary id="sb">Blocked (0)</summary><div id="blocked"></div></details>
<details><summary id="sn">Found but no metadata (0)</summary><div id="nometa"></div></details>
<details><summary id="se">Errors (0)</summary><div id="errors"></div></details>
<script>
const $=id=>document.getElementById(id);let es=null,c={};
function row(parent,text){const d=document.createElement('div');d.className='muted';d.textContent=text;parent.append(d)}
function upd(){$('stat').textContent=`checked ${c.done}/${c.total} · ${c.hit} hits · ${c.blocked} blocked · ${c.not_found} not found`;
 $('sb').textContent=`Blocked (${c.blocked})`;$('sn').textContent=`Found but no metadata (${c.found_no_metadata})`;$('se').textContent=`Errors (${c.error})`}
function card(r){const d=document.createElement('div');d.className='card';
 const h=document.createElement('h3');h.textContent=r.site;d.append(h);
 const a=document.createElement('a');a.textContent=r.profile_url||r.url;a.href=r.profile_url||r.url;a.target='_blank';a.rel='noopener';d.append(a);
 const t=document.createElement('table');
 for(const [k,v] of Object.entries(r.fields)){const tr=t.insertRow();tr.insertCell().textContent=k;tr.insertCell().textContent=typeof v==='object'?JSON.stringify(v):v}
 d.append(t);$('hits').append(d)}
function go(){const u=$('u').value.trim();if(!u)return;if(es)es.close();
 c={done:0,total:0,hit:0,blocked:0,not_found:0,found_no_metadata:0,error:0};
 for(const id of ['hits','blocked','nometa','errors','warns'])$(id).replaceChildren();
 const q=new URLSearchParams({username:u,test:$('test').checked,sites:$('sites').value.trim()});
 es=new EventSource('/scan?'+q);
 es.addEventListener('start',e=>{const s=JSON.parse(e.data);c.total=s.total;upd();
  if(s.skipped.length)row($('warns'),'Skipped (bad/missing url_template): '+s.skipped.join(', '));
  if(s.unknown_sites.length)row($('warns'),'Not in schemes: '+s.unknown_sites.join(', '));
  s.warnings.forEach(w=>row($('warns'),w))});
 for(const ev of ['hit','blocked','found_no_metadata','not_found','error']){
  es.addEventListener(ev,e=>{const r=JSON.parse(e.data);c.done++;c[ev]++;
   if(ev==='hit')card(r);
   else if(ev==='blocked')row($('blocked'),`${r.site}: ${r.reason} (HTTP ${r.http})`);
   else if(ev==='found_no_metadata')row($('nometa'),`${r.site}: ${r.url}`);
   else if(ev==='error')row($('errors'),`${r.site}: ${r.reason}`);
   upd()})}
 es.addEventListener('done',e=>{es.close();$('stat').textContent+=` · done in ${JSON.parse(e.data).seconds}s`});
 es.onerror=()=>{es.close()}}
$('u').addEventListener('keydown',e=>{if(e.key==='Enter')go()});
</script></body></html>"""


@app.get("/", response_class=HTMLResponse)
def home():
    return INDEX_HTML
