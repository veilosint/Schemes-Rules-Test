import asyncio
import os
import html as html_lib
import json
import re
import time
from functools import lru_cache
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
SITES_FILE = BASE_DIR / "sites.json"       # display name + logo domain per site (optional), shown on every result card
# Speed knobs. Change them in Render -> Environment (no code edit needed):
#   CONCURRENCY = how many sites are requested at the same time (default 20; try 250 on a paid instance)
#   TIMEOUT     = max seconds to wait per site (default 12; try 5-6 to cut off slow sites sooner)
# A single scheme can override TIMEOUT with its own  "timeout": 4  line.
CONCURRENCY = int(os.getenv("CONCURRENCY", "10"))          # free plan (512 MB, 0.1 CPU): keep this at 10 or lower
MAX_BODY = int(os.getenv("MAX_BODY", "2000000"))           # bytes of each page we keep; the rest is thrown away (saves memory)
EXTRACT_CONCURRENCY = int(os.getenv("EXTRACT_CONCURRENCY", "2"))  # pages being parsed at the same time
MAX_SCANS = int(os.getenv("MAX_SCANS", "1"))               # scans allowed at the same time (a 2nd one gets HTTP 429)
TIMEOUT = float(os.getenv("TIMEOUT", "12"))
# Residential proxy (optional). Set PROXY_URL in Render -> Environment, for example  http://USER:PASS@HOST:PORT
# Only schemes that contain  "proxy": true  use it (residential proxies are billed per GB, so everything else goes direct).
PROXY_URL = os.getenv("PROXY_URL", "").strip()


def _redact(text: str) -> str:
    """Never let the proxy address or password show up in a result, a log line or an error message."""
    if not PROXY_URL:
        return text
    out = text.replace(PROXY_URL, "[proxy]")
    m = re.match(r"^[a-z0-9+.-]+://([^:@/]+):([^@/]+)@", PROXY_URL, re.I)
    if m:
        out = out.replace(m.group(2), "***").replace(m.group(1), "***")
    return out
IMPERSONATE = "chrome"                     # curl_cffi TLS fingerprint
API_ACCEPT = "application/json, text/html;q=0.9, */*;q=0.8"
BROWSER_ACCEPT = "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8"

# "Test set" checkbox in the UI scans only these (keys must match scheme names)
TEST_SITES = [
    "en.wikipedia.org",
    "mojang.com",
    "mastodon.social",
    "audius.co",
    "learn.microsoft.com",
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


_SCHEME_CACHE: dict = {"sig": None, "value": None}


def load_site_info() -> dict:
    try:
        return json.loads(SITES_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


SITE_INFO = load_site_info()


def site_card_info(site: str) -> dict:
    """name / domain / logo for a result card. Falls back to a guess when the site is not in sites.json."""
    info = SITE_INFO.get(site) or {}
    host = site.split("/")[0]
    domain = info.get("domain") or host
    guess = host.split(".")[-2].capitalize() if "." in host else host
    logo = info.get("logo") or ("https://t2.gstatic.com/faviconV2?client=SOCIAL&type=FAVICON&fallback_opts=TYPE,SIZE,URL"
                                f"&url=https://{domain}&size=64")
    return {"name": info.get("name") or guess, "domain": domain, "logo": logo}


def load_schemes() -> tuple[dict, list[str]]:
    """Cached: only re-reads the files when one of them changes."""
    files = ([SCHEMES_FILE] if SCHEMES_FILE.exists() else []) + (sorted(SCHEMES_DIR.glob("*.json")) if SCHEMES_DIR.is_dir() else [])
    sig = tuple((str(f), f.stat().st_mtime_ns, f.stat().st_size) for f in files)
    if _SCHEME_CACHE["sig"] != sig:
        _SCHEME_CACHE["value"] = _load_schemes_uncached()
        _SCHEME_CACHE["sig"] = sig
    return _SCHEME_CACHE["value"]


def _load_schemes_uncached() -> tuple[dict, list[str]]:
    """Returns (schemes, warnings). Never raises on a bad file."""
    schemes: dict = {}
    warnings: list[str] = []
    families: list = []   # one shared scheme that fans out to many hosts (see "hosts")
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
            if isinstance(scheme, dict) and "hosts" in scheme:
                families.append((site, path.name, scheme))
                continue
            problem = validate_scheme(scheme)
            if problem:
                warnings.append(f"{site} ({path.name}): {problem}")
                scheme = dict(scheme) if isinstance(scheme, dict) else {}
                scheme["_problem"] = problem
            schemes[site] = scheme

    # Shared schemes: {"hosts": [...], "url_template": "https://{host}/...", ...} becomes one scheme per host.
    # A scheme you wrote for a host yourself always wins, so adding a host here never changes an existing site.
    for family, fname, base in families:
        hosts = base.get("hosts")
        if not isinstance(hosts, list) or not hosts:
            warnings.append(f"{family} ({fname}): 'hosts' must be a non-empty list")
            continue
        shared = {k: v for k, v in base.items() if k != "hosts"}
        for host in hosts:
            host = str(host).strip().lower()
            if not re.fullmatch(r"[a-z0-9]([a-z0-9.-]*[a-z0-9])?", host):
                warnings.append(f"{family} ({fname}): '{host}' is not a plain host name, skipped")
                continue
            if host in schemes:
                continue
            scheme = json.loads(json.dumps(shared).replace("{host}", host))
            problem = validate_scheme(scheme)
            if problem:
                warnings.append(f"{host} ({family} in {fname}): {problem}")
                scheme["_problem"] = problem
            schemes[host] = scheme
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
    if "timeout" in scheme and not isinstance(scheme["timeout"], (int, float)):
        return "timeout must be a number of seconds"
    if "proxy" in scheme and not isinstance(scheme["proxy"], bool):
        return "proxy must be true or false"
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
@lru_cache(maxsize=None)
def rx(pattern: str):
    return re.compile(pattern)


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
                m = rx(rule["pattern"]).search(unescaped)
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


_EXTRACT_SEM = None
_ACTIVE_SCANS = 0


def _extract_sem():
    global _EXTRACT_SEM
    if _EXTRACT_SEM is None:
        _EXTRACT_SEM = asyncio.Semaphore(max(1, EXTRACT_CONCURRENCY))
    return _EXTRACT_SEM


class _Capped:
    """Response whose body was read only up to MAX_BODY bytes (a huge download can never fill the memory)."""
    def __init__(self, r, content: bytes):
        self.status_code, self.headers, self.url, self.content = r.status_code, r.headers, r.url, content


async def _read_capped(r):
    buf = bytearray()
    try:
        async for chunk in r.aiter_content():
            buf += chunk
            if len(buf) >= MAX_BODY:
                break
    finally:
        await r.aclose()
    return bytes(buf[:MAX_BODY])


async def _fetch(session, sem, url: str, scheme: dict, accept: str):
    headers = {"Accept": accept}
    headers.update({str(k): str(v) for k, v in (scheme.get("headers") or {}).items()})  # optional per-scheme headers
    limit = scheme.get("timeout", TIMEOUT)
    async with sem:
        async def go():
            extra = {"proxy": PROXY_URL} if (scheme.get("proxy") and PROXY_URL) else {}
            r = await session.get(url, timeout=limit, allow_redirects=True, headers=headers, stream=True, **extra)
            if not hasattr(r, "aiter_content"):  # (test doubles) already fully read
                return r
            return _Capped(r, await _read_capped(r))
        return await asyncio.wait_for(go(), timeout=limit + 3)  # hard total deadline, also for slow-drip downloads


async def check_site(session, sem, site: str, scheme: dict, username: str, debug: bool = False) -> dict:
    url = build_url(scheme["url_template"], username)
    profile_url = build_url(scheme["profile_url_template"], username) if scheme.get("profile_url_template") else url
    base = {"site": site, **site_card_info(site), "url": url, "profile_url": profile_url}
    uname = username.lower()

    if scheme.get("proxy"):
        if not PROXY_URL:   # never silently go direct: the result would be a misleading "blocked"
            return {**base, "status": "error", "reason": "this site needs a proxy: set PROXY_URL in Render -> Environment"}
        base["via_proxy"] = True

    # {username}.site.com only works when the name is one valid DNS label. A name like "a.b" would build
    # a.b.site.com, which the wildcard cert (*.site.com) does not cover -> SSL errors that mean nothing.
    if re.match(r"^https?://\{username\}\.", scheme["url_template"]) and \
            not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", uname):
        return {**base, "status": "not_found",
                "reason": "skipped: username is not a valid subdomain (dots/underscores) for this site"}

    # Accept header: JSON-first for APIs. If a page answers 200 but our must_contain text is missing, the site probably
    # served a different variant for that header, so we retry once with a browser-style Accept.
    # A scheme can pin its own with  "accept": "..."  (then there is no retry).
    if scheme.get("accept"):
        accepts = [scheme["accept"]]
    else:
        accepts = [API_ACCEPT, BROWSER_ACCEPT]

    total_ms = 0
    for attempt, accept in enumerate(accepts):
        t_req = None
        try:
            t_req = time.perf_counter()
            r = await _fetch(session, sem, url, scheme, accept)
            total_ms += int((time.perf_counter() - t_req) * 1000)
            base["ms"] = total_ms
            status = r.status_code
            body = r.content[:MAX_BODY].decode("utf-8", errors="ignore")
            headers = {k.lower(): v for k, v in r.headers.items()}
            final_url = str(getattr(r, "url", url) or url)
            del r  # free the raw page right away
        except Exception as e:
            if t_req is not None:
                base["ms"] = total_ms + int((time.perf_counter() - t_req) * 1000)
            if "resolve host" in str(e).lower():  # {username}.site.com does not exist
                return {**base, "status": "not_found", "reason": "no such host (subdomain does not exist)"}
            if isinstance(e, asyncio.TimeoutError):
                return {**base, "status": "error", "reason": "timeout (no complete answer in time)"}
            return {**base, "status": "error", "reason": _redact(f"{type(e).__name__}: {str(e)[:120]}")}

        unescaped = html_lib.unescape(body)
        must = scheme.get("must_contain")
        has_must = (not must) or must in body or must in unescaped
        has_absent = any(a in body or a in unescaped for a in scheme.get("absence_strs", []))
        if scheme.get("check_type", "status_code") == "status_code":
            status_ok = 200 <= status < 300
        else:
            status_ok = status < 400

        # redirected somewhere that no longer contains the username = soft 404 (e.g. bounced to homepage)
        redirected_away = (
            final_url != url
            and uname not in final_url.lower()
            and uname not in unquote(final_url).lower()
            and not scheme.get("allow_redirect")   # set true for sites that redirect /name -> /user/show/123-name
        )

        dbg = {}
        if debug:  # /scan?debug=1 : shows what the server really received
            dbg = {"debug": {"attempt": attempt + 1, "accept": accept, "http": status, "final_url": final_url,
                             "content_type": headers.get("content-type"), "body_len": len(body),
                             "must_contain_found": has_must, "absence_found": has_absent,
                             "redirected_away": redirected_away, "head": body[:300]}}

        if has_must and not has_absent and status_ok and not redirected_away:
            async with _extract_sem():  # only a few pages are parsed at once (memory + a tiny CPU)
                fields = await asyncio.to_thread(extract_fields, scheme, body, unescaped)
            vf = scheme.get("verify_field")
            if vf:  # the page must report the same username we searched for
                got = str(fields.get(vf, "")).lstrip("@").lower()
                if got != uname.lstrip("@"):
                    return {**base, "status": "not_found", "http": status, **dbg,
                            "reason": f"verify_field '{vf}' did not match ({got or 'empty'})"}
            if fields:
                return {**base, "status": "hit", "http": status, "fields": fields, **dbg}
            return {**base, "status": "found_no_metadata", "http": status, **dbg,
                    "reason": "profile exists but no field matched, check the scheme"}

        reason = detect_block(status, body[:200000].lower(), headers)
        if reason:
            return {**base, "status": "blocked", "http": status, "reason": reason, **dbg}
        if redirected_away:
            return {**base, "status": "not_found", "http": status, "reason": f"redirected away to {final_url}", **dbg}
        if status_ok and not has_must and not has_absent and attempt + 1 < len(accepts):
            continue  # 200 but the profile marker is missing: retry with the browser Accept header
        why = {"reason": "page answered but must_contain text is missing (different page served?)"} \
            if (status_ok and not has_must and not has_absent) else {}
        return {**base, "status": "not_found", "http": status, **why, **dbg}



def sse(event: str, data: dict) -> str:
    # ensure_ascii=True: a lone surrogate (e.g. a bio cut inside an emoji) would otherwise crash the UTF-8 encoding and kill the whole stream
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=True)}\n\n"


@app.get("/scan")
async def scan(request: Request, username: str = Query(..., min_length=1, max_length=64),
               test: bool = True, sites: str = "", key: str = "", debug: bool = False):
    if API_KEY and API_KEY not in (key, request.headers.get("x-api-key", "")):
        raise HTTPException(status_code=401, detail="missing or wrong API key")
    if _ACTIVE_SCANS >= MAX_SCANS:
        raise HTTPException(status_code=429, detail="a scan is already running, wait for it to finish")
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
        global _ACTIVE_SCANS
        _ACTIVE_SCANS += 1
        t0 = time.time()
        yield sse("start", {"total": len(run), "skipped": skipped,
                            "unknown_sites": missing, "warnings": warnings})
        sem = asyncio.Semaphore(CONCURRENCY)
        tasks = []
        timings = []
        try:
            async with AsyncSession(impersonate=IMPERSONATE) as session:
                tasks = [asyncio.create_task(check_site(session, sem, s, schemes[s], username, debug)) for s in run]
                names = {t: s for t, s in zip(tasks, run)}
                pending = set(tasks)
                while pending:
                    done, pending = await asyncio.wait(pending, timeout=8, return_when=asyncio.FIRST_COMPLETED)
                    if not done:
                        yield ": ping\n\n"  # keeps the connection alive while slow sites are still running
                        continue
                    for fut in done:
                        try:
                            res = fut.result()
                        except Exception as e:
                            site = names.get(fut, "?")
                            res = {"site": site, **site_card_info(site), "url": "", "profile_url": "", "status": "error",
                                   "reason": f"{type(e).__name__}: {str(e)[:120]}"}
                        if res.get("ms") is not None:
                            timings.append((res["ms"], res["site"]))
                        yield sse(res["status"], res)
            slowest = [{"site": n, "ms": m} for m, n in sorted(timings, reverse=True)[:8]]
            yield sse("done", {"seconds": round(time.time() - t0, 1), "slowest": slowest})
        finally:
            _ACTIVE_SCANS -= 1
            for t in tasks:
                t.cancel()

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/proxy-test")
async def proxy_test():
    """Shows the IP the internet sees: direct (Render) and through PROXY_URL. Never returns the proxy address or password."""
    url = "https://api.ipify.org?format=json"
    out = {"proxy_configured": bool(PROXY_URL)}

    async def ip(proxy):
        try:
            async with AsyncSession(impersonate=IMPERSONATE) as sess:
                kw = {"proxy": proxy} if proxy else {}
                r = await sess.get(url, timeout=20, **kw)
                return (r.json() or {}).get("ip") if r.status_code == 200 else f"HTTP {r.status_code}"
        except Exception as e:
            return _redact(f"{type(e).__name__}: {str(e)[:120]}")

    out["direct_ip"] = await ip(None)
    if PROXY_URL:
        out["proxy_ip"] = await ip(PROXY_URL)
        out["different"] = bool(out["proxy_ip"]) and out["proxy_ip"] != out["direct_ip"]
    return out


@app.get("/schemes")
def schemes_status():
    schemes, warnings = load_schemes()
    return {
        "loaded": len(schemes),
        "usable": sum(usable(s) for s in schemes.values()),
        "warnings": warnings,
        "test_sites": {s: (s in schemes and usable(schemes[s])) for s in TEST_SITES},
    }


@app.get("/site-info")
def site_info():
    """name / domain / logo for every site that has a scheme (plus anything only listed in sites.json)."""
    schemes, _ = load_schemes()
    keys = list(dict.fromkeys(list(schemes) + list(SITE_INFO)))
    return {k: site_card_info(k) for k in keys}


LOGOS_HTML = """<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Logo check</title>
<style>
body{font-family:system-ui,sans-serif;max-width:1100px;margin:20px auto;padding:0 14px;background:#0f1115;color:#e6e6e6}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px;margin-top:12px}
.t{background:#1a1d24;border:1px solid #2a2f3a;border-radius:8px;padding:8px;font-size:12px;text-align:center}
.t.bad{border-color:#ef4444;background:#2a1717}.t.low{border-color:#f0b429}
.t .im{height:48px;display:flex;align-items:center;justify-content:center;background:#fff;border-radius:6px;margin-bottom:6px}
.t img{max-width:40px;max-height:40px}.k{color:#8a93a3;word-break:break-all}
textarea{width:100%;height:160px;background:#1a1d24;color:#eee;border:1px solid #333;border-radius:6px;font-family:monospace;font-size:12px}
button{padding:6px 12px;border:0;border-radius:6px;background:#3b82f6;color:#fff;cursor:pointer}.muted{color:#8a93a3;font-size:13px}
</style></head><body>
<h2>Logo check</h2>
<p id="sum" class="muted">loading...</p>
<label class="muted"><input id="only" type="checkbox"> show only problems</label>
<h3>Problems (paste into sites.json)</h3>
<textarea id="out" readonly placeholder="Missing / low-res logos will be listed here"></textarea>
<div class="grid" id="g"></div>
<script>
const $=id=>document.getElementById(id);let total=0,done=0,bad=[],low=[];
function upd(){$('sum').textContent=`${done}/${total} checked - ${bad.length} missing - ${low.length} low-res (under 32px)`;
 const all=bad.map(x=>[x,'missing']).concat(low.map(x=>[x,'low-res']));
 $('out').value=all.map(([x,w])=>`"${x.key}": {"name": ${JSON.stringify(x.name)}, "domain": ${JSON.stringify(x.domain)}, "logo": "PASTE_IMAGE_URL"},  // ${w}`).join('\\n')}
$('only').onchange=()=>$('g').classList.toggle('onlybad',$('only').checked);
const st=document.createElement('style');st.textContent='.onlybad .t:not(.bad):not(.low){display:none}';document.head.append(st);
fetch('/site-info').then(r=>r.json()).then(d=>{const keys=Object.keys(d);total=keys.length;upd();
 for(const k of keys){const v=d[k];const t=document.createElement('div');t.className='t';
  const im=document.createElement('div');im.className='im';const i=document.createElement('img');i.referrerPolicy='no-referrer';
  const fin=()=>{done++;upd()};
  i.onload=()=>{if(i.naturalWidth<32){t.classList.add('low');low.push({key:k,...v})}fin()};
  i.onerror=()=>{t.classList.add('bad');i.remove();im.textContent='?';im.style.color='#888';bad.push({key:k,...v});fin()};
  i.src=v.logo;im.append(i);t.append(im);
  const n=document.createElement('div');n.textContent=v.name;const kk=document.createElement('div');kk.className='k';kk.textContent=k;t.append(n,kk);$('g').append(t)}});
</script></body></html>"""


@app.get("/logos", response_class=HTMLResponse)
def logos_page():
    return LOGOS_HTML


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
 const h=document.createElement('h3');
 if(r.logo){const i=document.createElement('img');i.src=r.logo;i.width=20;i.height=20;i.referrerPolicy='no-referrer';i.style.cssText='vertical-align:middle;margin-right:8px;border-radius:4px;background:#fff';i.onerror=()=>i.remove();h.append(i)}
 h.append(r.name||r.site);
 if(r.name&&r.name!==r.site){const m=document.createElement('span');m.className='muted';m.style.cssText='font-size:12px;font-weight:normal;margin-left:8px';m.textContent=r.site;h.append(m)}
 d.append(h);
 const a=document.createElement('a');a.textContent=r.profile_url||r.url;a.href=r.profile_url||r.url;a.target='_blank';a.rel='noopener noreferrer';a.referrerPolicy='no-referrer';d.append(a);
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
  es.addEventListener(ev,e=>{if(e.data===undefined)return;const r=JSON.parse(e.data);c.done++;c[ev]++;
   if(ev==='hit')card(r);
   else if(ev==='blocked')row($('blocked'),`${r.name||r.site}: ${r.reason} (HTTP ${r.http})`);
   else if(ev==='found_no_metadata')row($('nometa'),`${r.name||r.site}: ${r.url}`);
   else if(ev==='error')row($('errors'),`${r.name||r.site}: ${r.reason}`);
   upd()})}
 es.addEventListener('done',e=>{es.close();$('stat').textContent+=` · done in ${JSON.parse(e.data).seconds}s`});
 es.onerror=e=>{if(e.data!==undefined)return;es.close()}}  // a site result named 'error' is also a data event: only a real connection error (no data) closes the stream
$('u').addEventListener('keydown',e=>{if(e.key==='Enter')go()});
</script></body></html>"""


@app.get("/", response_class=HTMLResponse)
def home():
    return INDEX_HTML
