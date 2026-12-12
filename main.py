import html as html_lib
import json
import re
import traceback
import urllib.error
import urllib.request
from urllib.parse import urlparse
from bs4 import BeautifulSoup
from fastapi import FastAPI
from fastapi.responses import JSONResponse

app = FastAPI(title="Profile Rule Tester")

def load_schemes():
    with open("schemes.json", "r", encoding="utf-8") as f:
        return json.load(f)

def fetch_html(url: str) -> tuple[int, str]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Accept": "application/json, text/html, application/xhtml+xml, */*;q=0.8",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as res:
            return res.status, res.read().decode("utf-8", errors="ignore")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="ignore")

def get_nested_value(data: dict, path: str):
    current = data
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return None
    return current

def extract_js_var(html: str, var_name: str) -> dict:
    pattern = r"(?:var|let|const|window\.)\s*" + re.escape(var_name) + r"\s*=\s*\{"
    match = re.search(pattern, html)
    if not match:
        return {}
    start_idx = match.end() - 1
    try:
        obj, _ = json.JSONDecoder().raw_decode(html[start_idx:])
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}

@app.get("/")
def home():
    return {"status": "online", "docs": "Go to /docs to test URLs"}

@app.get("/parse")
def parse_profile(url: str):
    try:
        clean_url = url.strip()
        if not clean_url.startswith(("http://", "https://")):
            clean_url = "https://" + clean_url

        status, html = fetch_html(clean_url)
        unescaped_html = html_lib.unescape(html)
        soup = BeautifulSoup(html, "html.parser")
        schemes = load_schemes()
        domain = urlparse(clean_url).netloc.replace("www.", "")

        matched_scheme = None
        for site_key, rules in schemes.items():
            if site_key.lower() in domain.lower():
                matched_scheme = (site_key, rules)
                break

        custom_data = {}
        valid_profile = True
        parsed_scripts = {}
        parsed_js_vars = {}

        if matched_scheme:
            site_name, rules = matched_scheme
            if "must_contain" in rules and rules["must_contain"] not in html and rules["must_contain"] not in unescaped_html:
                valid_profile = False

            for field_name, rule in rules.get("fields", {}).items():
                if rule["type"] == "meta":
                    tag = soup.find("meta", attrs={rule["attr"]: rule["key"]})
                    custom_data[field_name] = tag["content"].strip() if tag and tag.get("content") else None

                elif rule["type"] == "regex":
                    match = re.search(rule["pattern"], unescaped_html)
                    val = match.group(1) if (match and match.lastindex) else None
                    custom_data[field_name] = val.strip().replace("\\/", "/") if val is not None else None

                elif rule["type"] == "json_script":
                    script_key = rule.get("script_id") or rule.get("script_prefix", "")
                    if script_key not in parsed_scripts:
                        if "script_id" in rule:
                            script_tag = soup.find("script", attrs={"id": rule["script_id"]})
                        else:
                            script_tag = soup.find("script", attrs={"id": re.compile("^" + re.escape(rule["script_prefix"]))})
                        parsed_scripts[script_key] = json.loads(script_tag.string) if script_tag and script_tag.string else {}
                    custom_data[field_name] = get_nested_value(parsed_scripts[script_key], rule["path"])

                elif rule["type"] == "js_var":
                    var_name = rule["var_name"]
                    if var_name not in parsed_js_vars:
                        parsed_js_vars[var_name] = extract_js_var(html, var_name)
                    custom_data[field_name] = get_nested_value(parsed_js_vars[var_name], rule["path"])

        og_fallback = {}
        for og_key in ["og:title", "og:description", "og:image", "og:url"]:
            tag = soup.find("meta", attrs={"property": og_key})
            if tag and tag.get("content"):
                og_fallback[og_key] = tag["content"].strip()

        lower_html = html.lower()
        page_title = soup.title.string.strip() if soup.title and soup.title.string else None

        if "cf-browser-verification" in lower_html or "just a moment..." in lower_html or "https://cloudflare.com" in lower_html:
            diagnosis = "CLOUDFLARE_CHALLENGE (Needs Tier 2 curl_cffi+Proxy or Tier 3 Scraper API)"
        elif status == 403:
            diagnosis = "BLOCKED_403 (IP or TLS Fingerprint Blocked -> Test Tier 2)"
        elif status == 429:
            diagnosis = "RATE_LIMITED_429 (Needs Rotating Proxy)"
        elif "enable javascript" in lower_html or (not og_fallback and not custom_data and len(html) < 5000):
            diagnosis = "JS_REQUIRED (Look for hidden JSON API or use Tier 3 Scraper API)"
        else:
            diagnosis = "CLEAN_HTML (Ready for Tier 1 Free Extraction)"

        return {
            "url": clean_url,
            "http_status": status,
            "diagnosis": diagnosis,
            "page_title": page_title,
            "matched_scheme": matched_scheme[0] if matched_scheme else None,
            "valid_profile": valid_profile,
            "extracted": custom_data,
            "og_fallback": og_fallback,
        }

    except Exception as e:
        return JSONResponse(
            status_code=500,
            content={
                "error": str(e),
                "type": type(e).__name__,
                "details": traceback.format_exc().splitlines()[-3:],
            },
        )
