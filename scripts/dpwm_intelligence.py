import os
import re
import json
import hashlib
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from datetime import datetime, timezone
from itertools import combinations

ROOT = "site/data"
MAX_TEXT = 12000
HEADERS = {"User-Agent": "DPWM-ResearchBot/1.0"}

STOP = set("""
the a an and or but if then than that this these those is are was were
be been being to of in on at for from by with about into over after
before during as it its their they them he she his her we our you your
le la les un une des du de et ou mais donc car que qui quoi dont dans
sur sous avec pour par est sont était étaient être avoir fait faire
cette ces ce cet son sa ses leur leurs nous vous ils elles il elle
au aux en ne pas plus moins aussi comme selon entre après avant
""".split())

NEGATIONS = {
    "not", "no", "never", "neither", "without", "denies",
    "denied", "false", "incorrect", "non", "aucun", "aucune",
    "jamais", "sans", "nie", "pas"
}

COUNTRY_COORDS = {
    "france": [46.2, 2.2],
    "united states": [39.8, -98.6],
    "usa": [39.8, -98.6],
    "united kingdom": [55.3, -3.4],
    "uk": [55.3, -3.4],
    "germany": [51.1, 10.4],
    "china": [35.8, 104.1],
    "russia": [61.5, 105.3],
    "ukraine": [48.3, 31.1],
    "israel": [31.0, 34.8],
    "palestine": [31.9, 35.2],
    "iran": [32.4, 53.6],
    "japan": [36.2, 138.2],
    "india": [20.5, 78.9],
    "canada": [56.1, -106.3],
    "brazil": [-10.8, -52.9],
    "australia": [-25.2, 133.7],
    "mexico": [23.6, -102.5],
    "italy": [41.8, 12.5],
    "spain": [40.4, -3.7],
    "poland": [51.9, 19.1],
    "turkey": [38.9, 35.2],
    "syria": [34.8, 38.9],
    "iraq": [33.2, 43.6],
    "sudan": [12.8, 30.2],
    "egypt": [26.8, 30.8],
    "south korea": [36.5, 127.9],
    "north korea": [40.3, 127.5],
    "taiwan": [23.7, 120.9],
    "saudi arabia": [23.8, 45.0],
    "south africa": [-30.5, 22.9],
    "nigeria": [9.0, 8.6],
    "ethiopia": [9.1, 40.5],
    "kenya": [0.2, 37.9],
    "lebanon": [33.9, 35.8],
    "romania": [45.9, 24.9],
    "sweden": [60.1, 18.6],
    "norway": [60.4, 8.4],
    "netherlands": [52.1, 5.3]
}

class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.parts.append(data.strip())

def clean_html(value):
    parser = TextExtractor()
    try:
        parser.feed(value or "")
        return " ".join(parser.parts)
    except Exception:
        return re.sub(r"<[^>]+>", " ", value or "")

def fetch(url, limit=MAX_TEXT):
    request = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=15) as response:
        return response.read(limit * 4).decode("utf-8", "replace")

def normalize(value):
    value = value.lower()
    value = re.sub(r"https?://\S+", " ", value)
    value = re.sub(r"[^a-zA-ZÀ-ÿ0-9%.-]", " ", value)
    return re.sub(r"\s+", " ", value).strip()

def tokens(value):
    return {
        word for word in normalize(value).split()
        if len(word) > 2 and word not in STOP
    }

def stable_id(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:20]

def get_domain(url):
    try:
        return urllib.parse.urlparse(url).netloc.lower().removeprefix("www.")
    except Exception:
        return ""

def extract_date(value):
    if not value:
        return ""
    try:
        from email.utils import parsedate_to_datetime
        return parsedate_to_datetime(value).isoformat()
    except Exception:
        return value[:80]

def locate(text):
    normalized = normalize(text)
    for country, coords in COUNTRY_COORDS.items():
        if re.search(r"\b" + re.escape(country) + r"\b", normalized):
            return {
                "name": country.title(),
                "lat": coords[0],
                "lon": coords[1],
                "precision": "country"
            }
    return None

def extract_entities(text):
    pattern = r"\b(?:[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ]+(?:\s+[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ]+){0,3})\b"
    results = []
    for match in re.findall(pattern, text):
        if match.lower() not in STOP and match not in results:
            results.append(match)
    return results[:25]

def extract_numbers(text):
    return re.findall(
        r"(?<!\w)\d+(?:[.,]\d+)?\s*(?:%|percent|million|billion|thousand|km|people|deaths|casualties)?",
        text.lower()
    )

def polarity(text):
    words = set(normalize(text).split())
    return -1 if words.intersection(NEGATIONS) else 1

def split_sentences(text):
    return [
        part.strip()
        for part in re.split(r"(?<=[.!?])\s+|\n+", text)
        if len(part.strip()) >= 35
    ]

def extract_claims(article):
    indicators = {
        "said", "says", "reported", "according", "confirmed",
        "announced", "claims", "found", "shows", "revealed",
        "denied", "will", "has", "have", "was", "is", "are",
        "selon", "confirme", "annonce", "indique", "affirme",
        "a annoncé", "serait", "sera", "est", "sont", "aurait"
    }

    sentences = split_sentences(article["text"])
    selected = []

    for sentence in sentences:
        if len(sentence) > 700:
            continue
        if len(tokens(sentence)) < 5:
            continue
        if any(term in normalize(sentence).split() for term in indicators):
            selected.append(sentence)

    if not selected and sentences:
        selected = sorted(
            sentences,
            key=lambda item: len(tokens(item)),
            reverse=True
        )[:2]

    return selected[:8]

def similarity(first, second):
    a, b = tokens(first), tokens(second)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)

def analyze_claim(sentence, article):
    words = tokens(sentence)
    numbers = extract_numbers(sentence)
    entities = extract_entities(sentence)

    score = 0.25
    score += 0.15 if len(words) >= 7 else 0
    score += 0.10 if numbers else 0
    score += 0.10 if entities else 0
    score += 0.10 if article["domain"] else 0
    score += 0.10 if len(sentence) >= 60 else 0

    return {
        "id": stable_id(article["url"] + sentence),
        "text": sentence,
        "source": article["source"],
        "domain": article["domain"],
        "url": article["url"],
        "date": article["date"],
        "entities": entities,
        "numbers": numbers,
        "negated": polarity(sentence) < 0,
        "location": locate(sentence + " " + article["title"]),
        "confidence": round(min(score, 0.80), 2),
        "decision": "review_required",
        "reason": "Awaiting comparison with independent sources",
        "matches": []
    }

def load_feeds():
    path = ROOT + "/sources/feeds.json"

    defaults = [
        {"name": "BBC World", "url": "https://feeds.bbci.co.uk/news/world/rss.xml"},
        {"name": "BBC Science", "url": "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml"},
        {"name": "NASA", "url": "https://www.nasa.gov/feed/"}
    ]

    try:
        with open(path, encoding="utf-8") as file:
            data = json.load(file)

        if isinstance(data, dict):
            data = data.get("feeds", [])

        if not isinstance(data, list):
            raise ValueError("Expected a list of feeds")

        feeds = []
        for item in data:
            if isinstance(item, str):
                item = {"name": get_domain(item), "url": item}

            if not isinstance(item, dict):
                continue

            url = item.get("url") or item.get("feed_url")
            if not isinstance(url, str) or not url.startswith(("http://", "https://")):
                continue

            feeds.append({
                "name": str(item.get("name") or get_domain(url)),
                "url": url
            })

        return feeds or defaults

    except (OSError, ValueError, TypeError) as error:
        print("Feed configuration warning:", str(error))
        return defaults

def collect():
    articles = []
    errors = []

    for feed in load_feeds():
        try:
            xml = fetch(feed["url"], 1000000)
            root = ET.fromstring(xml)

            entries = root.findall(".//item")
            if not entries:
                entries = root.findall(".//{http://www.w3.org/2005/Atom}entry")

            for entry in entries[:100]:
                title = entry.findtext("title") or ""
                link = entry.findtext("link") or ""

                if not link:
                    link_element = entry.find("{http://www.w3.org/2005/Atom}link")
                    if link_element is not None:
                        link = link_element.attrib.get("href", "")

                description = (
                    entry.findtext("description")
                    or entry.findtext("{http://www.w3.org/2005/Atom}summary")
                    or ""
                )

                published = (
                    entry.findtext("pubDate")
                    or entry.findtext("{http://www.w3.org/2005/Atom}published")
                    or ""
                )

                if not title or not link.startswith(("http://", "https://")):
                    continue

                text = clean_html(description)

                try:
                    page = clean_html(fetch(link))
                    if len(page) > len(text):
                        text = page[:MAX_TEXT]
                except Exception:
                    pass

                articles.append({
                    "id": stable_id(link),
                    "title": title[:400],
                    "url": link,
                    "source": feed["name"],
                    "domain": get_domain(link),
                    "date": extract_date(published),
                    "text": (title + ". " + text)[:MAX_TEXT]
                })

        except Exception as error:
            errors.append({
                "source": feed["name"],
                "error": str(error)[:250]
            })

    unique = {article["url"]: article for article in articles}
    return list(unique.values()), errors

def main():
    now = datetime.now(timezone.utc).isoformat()
    articles, errors = collect()
    claims = []

    for article in articles:
        for sentence in extract_claims(article):
            claims.append(analyze_claim(sentence, article))

    pairs = []

    for first, second in combinations(claims, 2):
        if first["domain"] == second["domain"]:
            continue

        score = similarity(first["text"], second["text"])
        if score < 0.25:
            continue

        same_numbers = set(first["numbers"]) == set(second["numbers"])
        opposite = first["negated"] != second["negated"]
        different_numbers = (
            bool(first["numbers"])
            and bool(second["numbers"])
            and not same_numbers
        )

        conflict = opposite or (different_numbers and score >= 0.40)

        if conflict:
            status = "potential_contradiction"
            reason = (
                "Opposite polarity detected"
                if opposite else "Different numerical information detected"
            )

            for claim in (first, second):
                claim["decision"] = "flagged"
                claim["reason"] = reason
                claim["confidence"] = min(
                    0.95,
                    round(claim["confidence"] + score * 0.2, 2)
                )
        else:
            status = "similar_claim"
            reason = "Similar statements found in independent domains"

            if score >= 0.45:
                for claim in (first, second):
                    if claim["decision"] != "flagged":
                        claim["decision"] = "corroborated"
                        claim["reason"] = reason
                        claim["confidence"] = min(
                            0.90,
                            round(claim["confidence"] + score * 0.15, 2)
                        )

        pair = {
            "id": stable_id(first["id"] + second["id"]),
            "first": first["id"],
            "second": second["id"],
            "similarity": round(score, 3),
            "status": status,
            "reason": reason
        }

        pairs.append(pair)
        first["matches"].append(second["id"])
        second["matches"].append(first["id"])

    for claim in claims:
        claim["matches"] = claim["matches"][:10]

    result = {
        "generated_at": now,
        "engine": "DPWM Intelligence",
        "engine_version": "1.0.1",
        "external_ai": False,
        "articles_analyzed": len(articles),
        "claims_extracted": len(claims),
        "comparisons": len(pairs),
        "potential_contradictions": sum(
            pair["status"] == "potential_contradiction"
            for pair in pairs
        ),
        "articles": [
            {key: value for key, value in article.items() if key != "text"}
            for article in articles
        ],
        "claims": claims,
        "comparisons_data": pairs,
        "collection_errors": errors
    }

    os.makedirs(ROOT + "/public", exist_ok=True)
    os.makedirs(ROOT + "/reports", exist_ok=True)

    with open(ROOT + "/public/intelligence.json", "w", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)

    with open(ROOT + "/reports/latest-collection.json", "w", encoding="utf-8") as file:
        json.dump({
            "generated_at": now,
            "articles": len(articles),
            "claims": len(claims),
            "comparisons": len(pairs),
            "errors": errors
        }, file, ensure_ascii=False, indent=2)

    print(json.dumps({
        "articles": len(articles),
        "claims": len(claims),
        "comparisons": len(pairs),
        "contradictions": result["potential_contradictions"],
        "errors": len(errors)
    }, indent=2))

if __name__ == "__main__":
    main()
