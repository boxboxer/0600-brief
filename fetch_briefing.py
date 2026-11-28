import os
import re
import json
import urllib.request
import xml.etree.ElementTree as ET
from urllib.parse import urlparse
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

IST = timezone(timedelta(hours=5, minutes=30))
NOW_UTC = datetime.now(timezone.utc)
CUTOFF = NOW_UTC - timedelta(hours=24)

VERIFIED_DOMAINS = {
    "reuters.com", "ft.com", "bloomberg.com", "wsj.com", "cnbc.com",
    "rbi.org.in", "sebi.gov.in", "nseindia.com", "bseindia.com",
    "business-standard.com", "livemint.com", "economictimes.indiatimes.com", "moneycontrol.com",
    "pib.gov.in", "isro.gov.in", "spacenews.com", "flightglobal.com", "aviationweek.com",
    "defensenews.com", "janes.com", "formula1.com", "fia.com", "motogp.com",
    "fiawec.com", "autosport.com", "motorsport.com", "thehindu.com",
    "indianexpress.com", "bbc.co.uk", "bbc.com"
}

FEEDS = {
    "equities": [
        "https://www.business-standard.com/rss/markets-106.rss",
        "https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms",
        "https://www.livemint.com/rss/markets",
    ],
    "macro": [
        "https://www.business-standard.com/rss/economy-102.rss",
        "https://www.cnbc.com/id/20910258/device/rss/rss.html",
        "https://www.ft.com/rss/home",
    ],
    "aerospace": [
        "https://spacenews.com/feed/",
        "https://www.flightglobal.com/rss",
        "https://www.defensenews.com/arc/outboundfeeds/rss/?outputType=xml",
        "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3",
    ],
    "motorsport": [
        "https://www.autosport.com/rss/f1/news/",
        "https://www.autosport.com/rss/motogp/news/",
        "https://www.autosport.com/rss/wec/news/",
    ],
    "general": [
        "https://feeds.bbci.co.uk/news/world/rss.xml",
        "https://www.thehindu.com/news/national/feeder/default.rss",
    ],
}

INDEX_SYMBOLS = {
    "india": [
        ("NIFTY 50", "^NSEI"),
        ("BSE SENSEX", "^BSESN"),
        ("NIFTY BANK", "^NSEBANK"),
        ("INDIA VIX", "^INDIAVIX"),
    ],
    "global": [
        ("S&P 500", "^GSPC"),
        ("NASDAQ", "^IXIC"),
        ("DOW JONES", "^DJI"),
        ("NIKKEI 225", "^N225"),
    ],
    "movers": [
        ("BEL", "BEL.NS"),
        ("HAL", "HAL.NS"),
        ("INFOSYS", "INFY.NS"),
        ("RELIANCE", "RELIANCE.NS"),
        ("HDFC BANK", "HDFCBANK.NS"),
    ],
}


def is_verified_url(url: str) -> bool:
    try:
        host = urlparse(url).hostname or ""
        host = host.lower().removeprefix("www.")
        return any(host == d or host.endswith("." + d) for d in VERIFIED_DOMAINS)
    except Exception:
        return False


def strip_html(raw: str) -> str:
    return re.sub(r"<[^>]+>", "", raw or "").strip()


def fetch_quote(ticker: str):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?interval=1d&range=2d"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    data = json.loads(urllib.request.urlopen(req, timeout=10).read())
    meta = data["chart"]["result"][0]["meta"]
    price = float(meta["regularMarketPrice"])
    prev = float(meta.get("chartPreviousClose") or meta.get("previousClose") or price)
    diff = price - prev
    pct = (diff / prev * 100) if prev else 0.0
    return {
        "value": f"{price:,.2f}",
        "change": f"{pct:+.2f}%",
        "up": diff >= 0,
    }


def collect_indices():
    result = {"india": [], "global": [], "movers": []}
    for name, sym in INDEX_SYMBOLS["india"]:
        try:
            q = fetch_quote(sym)
            result["india"].append({"name": name, **q})
        except Exception:
            continue
    for name, sym in INDEX_SYMBOLS["global"]:
        try:
            q = fetch_quote(sym)
            result["global"].append({"name": name, **q})
        except Exception:
            continue
    for sym_label, sym in INDEX_SYMBOLS["movers"]:
        try:
            q = fetch_quote(sym)
            result["movers"].append({"symbol": sym_label, "change": q["change"], "up": q["up"]})
        except Exception:
            continue
    return result


def parse_timestamp(date_str: str):
    if not date_str:
        return None
    try:
        dt = parsedate_to_datetime(date_str)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        pass
    try:
        dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def collect_articles():
    articles = []
    for cat, urls in FEEDS.items():
        for feed_url in urls:
            try:
                req = urllib.request.Request(feed_url, headers={"User-Agent": "Mozilla/5.0"})
                xml_bytes = urllib.request.urlopen(req, timeout=12).read()
                root = ET.fromstring(xml_bytes)

                # Standard RSS <item>
                for item in root.findall(".//item")[:15]:
                    link = (item.findtext("link") or "").strip()
                    if not is_verified_url(link):
                        continue
                    dt = parse_timestamp(item.findtext("pubDate"))
                    if dt and dt >= CUTOFF:
                        articles.append({
                            "category": cat,
                            "title": strip_html(item.findtext("title")),
                            "desc": strip_html(item.findtext("description"))[:360],
                            "url": link,
                        })

                # Atom <entry> fallback
                for entry in root.findall(".//{http://www.w3.org/2005/Atom}entry")[:15]:
                    link_el = entry.find("{http://www.w3.org/2005/Atom}link")
                    link = (link_el.attrib.get("href", "") if link_el is not None else "").strip()
                    if not is_verified_url(link):
                        continue
                    pub_el = entry.find("{http://www.w3.org/2005/Atom}updated") or entry.find("{http://www.w3.org/2005/Atom}published")
                    dt = parse_timestamp(pub_el.text if pub_el is not None else "")
                    if dt and dt >= CUTOFF:
                        title_el = entry.find("{http://www.w3.org/2005/Atom}title")
                        sum_el = entry.find("{http://www.w3.org/2005/Atom}summary")
                        articles.append({
                            "category": cat,
                            "title": strip_html(title_el.text if title_el is not None else ""),
                            "desc": strip_html(sum_el.text if sum_el is not None else "")[:360],
                            "url": link,
                        })
            except Exception:
                continue
    return articles


def call_gemini(api_key: str, prompt: str):
    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.2
        }
    }).encode("utf-8")

    last_err = None
    for model in ("gemini-2.5-flash", "gemini-2.0-flash"):
        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        try:
            req = urllib.request.Request(endpoint, data=payload, headers={"Content-Type": "application/json"})
            raw = json.loads(urllib.request.urlopen(req, timeout=50).read())
            return json.loads(raw["candidates"][0]["content"]["parts"][0]["text"])
        except Exception as exc:
            last_err = exc
            continue
    raise RuntimeError(f"All Gemini endpoints failed: {last_err}")


def synthesize_briefing(indices, articles):
    api_key = os.environ["GEMINI_API_KEY"]
    now_ist = datetime.now(IST)
    atis_letters = ["ALPHA", "BRAVO", "CHARLIE", "DELTA", "ECHO", "FOXTROT", "GOLF"]
    atis_code = f"INFO {atis_letters[now_ist.weekday()]}"

    prompt = f"""
You are an institutional equity, macro-finance, defense & civil aerospace, motorsport-engineering, and global intelligence analyst.
Current IST time: {now_ist.strftime('%A, %d %b %Y · %I:%M %p IST')}.

Using ONLY the verified past-24-hour articles below, output a valid JSON object (no markdown fences) matching this exact schema:
{{
  "generated_ist": "{now_ist.strftime('%d %b %Y · 06:00 AM IST')}",
  "atis_code": "{atis_code}",
  "motorsport_schedule": [
    {{"series": "F1 / MotoGP / WEC", "session": "Qualifying / Sprint / Race", "ist_time": "Day, Time IST"}}
  ],
  "items": [
    {{
      "category": "equities | macro | aerospace | motorsport | general",
      "priority": true,
      "tag": "Short niche tag (e.g., NSE Flows, RBI Liquidity, ISRO & Space, Defense PSU, F1 Aero, Global Macro)",
      "headline": "Sharp institutional headline",
      "summary": "2-sentence factual breakdown citing hard numbers (bps, INR/USD figures, order-book values, orbital/aircraft specs, lap deltas).",
      "takeaway": "1-2 sentences on second-order market, industrial, or technical impact.",
      "source": "Reputed Publisher Name",
      "url": "Exact URL from the input list"
    }}
  ]
}}

STRICT RULES:
- Never invent or alter any URL; copy the exact 'url' from the input articles.
- Select 3–4 items for 'equities' (Nifty/Sensex drivers, FPI/DII flows, sector rotation, earnings, IPOs).
- Select 2–3 items for 'macro' (RBI liquidity/CRR/repo, G-Sec yields, INR/USD, global central banks, commodities).
- Select 3–4 items for 'aerospace' covering BOTH defense (MoD/DAC, DRDO, HAL/BEL/MDL, EW/UAVs) AND general/civil aerospace (ISRO/IN-SPACe, commercial space, Boeing/Airbus, DGCA/FAA, MRO).
- Select 2–3 items for 'motorsport' (F1, MotoGP, WEC technical/regulatory updates; populate 'motorsport_schedule' ONLY if a race weekend is active Thu–Mon, converting all times to IST).
- Select 2–3 high-signal 'general' items (major Indian policy/Supreme Court rulings, global geopolitics, science/infra milestones).
- Mark the top 5 highest-impact cross-sector items with "priority": true.

Verified Input Articles:
{json.dumps(articles[:70], ensure_ascii=False)}
"""

    parsed = call_gemini(api_key, prompt)
    parsed["indices"] = indices
    parsed["items"] = [i for i in parsed.get("items", []) if is_verified_url(i.get("url", ""))]

    with open("briefing.json", "w", encoding="utf-8") as f:
        json.dump(parsed, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    idx = collect_indices()
    arts = collect_articles()
    synthesize_briefing(idx, arts)
