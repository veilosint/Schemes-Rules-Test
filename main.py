import json
import re
import urllib.request
from urllib.parse import urlparse
from bs4 import BeautifulSoup
from fastapi import FastAPI, HTTPException

app = FastAPI(title="Profile Rule Tester")

def load_schemes():
    with open("schemes.json", "r", encoding="utf-8") as f:
        return json.load(f)

def fetch_html(url: str) -> tuple[int, str]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        },
    )
    with urllib.request.urlopen(req, timeout=10) as res:
        return res.status, res.read().decode("utf-8", errors="ignore")

@app.get("/parse")
def parse_profile(url: str):
    try:
        status, html = fetch_html(url)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to fetch URL: {e}")

    soup = BeautifulSoup(html, "html.parser")
    schemes = load_schemes()
    domain = urlparse(url).netloc.replace("www.", "")

    # 1. Check if we have a custom scheme for this domain
    matched_scheme = None
    for site_key, rules in schemes.items():
        if site_key.lower() in domain.lower():
            matched_scheme = (site_key, rules)
            break

    custom_data = {}
    valid_profile = True

    if matched_scheme:
        site_name, rules = matched_scheme
        if "must_contain" in rules and rules["must_contain"] not in html:
            valid_profile = False

        for field_name, rule in rules.get("fields", {}).items():
            if rule["type"] == "meta":
                tag = soup.find("meta", attrs={rule["attr"]: rule["key"]})
                custom_data[field_name] = tag["content"].strip() if tag and tag.get("content") else None
            elif rule["type"] == "regex":
                match = re.search(rule["pattern"], html)
                custom_data[field_name] = match.group(1).strip() if match else None

    # 2. Always grab universal Open Graph fallback tags for comparison
    og_fallback = {}
    for og_key in ["og:title", "og:description", "og:image", "og:url"]:
        tag = soup.find("meta", attrs={"property": og_key})
        if tag and tag.get("content"):
            og_fallback[og_key] = tag["content"].strip()

    return {
        "url": url,
        "http_status": status,
        "matched_scheme": matched_scheme[0] if matched_scheme else None,
        "valid_profile": valid_profile,
        "extracted": custom_data,
        "og_fallback": og_fallback,
    }
