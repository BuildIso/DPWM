import os
import re
import json
import hashlib
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import defaultdict, Counter

ROOT = "site/data"
STATE_PATH = ".dpwm/intelligence_state.json"
OUTPUT_PATH = ROOT + "/public/intelligence.json"
REPORT_PATH = ROOT + "/reports/latest-collection.json"

MAX_TEXT = 16000
MAX_FEED_ENTRIES = 100
MAX_NEW_ARTICLES_PER_RUN = 500
MAX_STORED_ARTICLES = 8000
MAX_STORED_CLAIMS = 12000
MAX_COMPARISON_CANDIDATES = 60000
MAX_COMPARISONS_OUTPUT = 20000
RETENTION_DAYS = 120
WORKERS = 12

HEADERS = {
    "User-Agent": "DPWM-ResearchBot/2.0",
    "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, text/html"
}

STOP = set("""
the a an and or but if then than that this these those is are was were
be been being to of in on at for from by with about into over after
before during as it its their they them he she his her we our you your
le la les un une des du de et ou mais donc car que qui quoi dont dans
sur sous avec pour par est sont était étaient être avoir fait faire
cette ces ce cet son sa ses leur leurs nous vous ils elles il elle
au aux en ne pas plus moins aussi comme selon entre après avant
der die das ein eine und oder aber wenn dann als von zu mit auf für
ist sind war waren nicht kein keine auch nach vor über unter bei
del los las una uno unos unas por para como desde hasta entre
el ella ellos ellas que con sin sus su es son fue eran
""".split())

NEGATIONS = {
    "not", "no", "never", "neither", "without", "denies",
    "denied", "false", "incorrect", "non", "aucun", "aucune",
    "jamais", "sans", "nie", "pas", "nicht", "kein", "keine",
    "nunca", "sin"
}

INDICATORS = set("""
said says reported according confirmed announced claims found
shows revealed denied stated declared warned estimated expects
believes suggests indicates proves discovered identified
will has have was were is are remains becomes reached increased
decreased caused killed injured signed approved rejected
selon confirme confirmee annoncé annonce affirme indique
déclaré declare estime estimee révèle revele avertit
serait sera sont est était auraient aurait ont a été
""".split())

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
        if tag in ("script", "style", "noscript", "svg", "nav", "footer"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg", "nav", "footer"):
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
    with urllib.request.urlopen(request, timeout=18) as response:
        return response.read(limit * 4).decode("utf-8", "replace")

def normalize(value):
    value = str(value or "").lower()
    value = re.sub(r"https?://\S+", " ", value)
    value = re.sub(r"[^a-zA-ZÀ-ÿ0-9%.-]", " ", value)
    return re.sub(r"\s+", " ", value).strip()

def tokens(value):
    return {
        word for word in normalize(value).split()
        if len(word) > 2 and word not in STOP
    }

def stable_id(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:24]

def canonical_url(url):
    try:
        parsed = urllib.parse.urlsplit(url.strip())
        tracking = {
            "fbclid", "gclid", "mc_cid", "mc_eid",
            "ref", "source", "campaign"
        }
        query = [
            (key, value)
            for key, value in urllib.parse.parse_qsl(parsed.query)
            if not key.lower().startswith("utm_")
            and key.lower() not in tracking
        ]
        return urllib.parse.urlunsplit((
            parsed.scheme.lower(),
            parsed.netloc.lower().removeprefix("www."),
            parsed.path.rstrip("/"),
            urllib.parse.urlencode(sorted(query)),
            ""
        ))
    except Exception:
        return url.strip()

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
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).isoformat()
        except Exception:
            return value[:80]

def date_is_recent(value):
    if not value:
        return True
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed >= datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)
    except Exception:
        return True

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
    return results[:20]

def extract_numbers(text):
    pattern = r"(?<!\w)\d+(?:[.,]\d+)?\s*(?:%|percent|million|billion|thousand|km|people|deaths|casualties)?"
    values = re.findall(pattern, text.lower())
    return sorted({
        re.sub(r"\s+", "", value.replace(",", "."))
        for value in values
    })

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
    sentences = split_sentences(article["text"])
    selected = []

    for sentence in sentences:
        if len(sentence) > 700:
            continue

        words = tokens(sentence)
        if len(words) < 6:
            continue

        if words.intersection(INDICATORS):
            selected.append(sentence)

    if not selected and sentences:
        selected = sorted(
            sentences,
            key=lambda item: len(tokens(item)),
            reverse=True
        )[:2]

    unique = []
    seen = set()

    for sentence in selected:
        fingerprint = normalize(sentence)
        if fingerprint not in seen:
            seen.add(fingerprint)
            unique.append(sentence)

    return unique[:8]

def analyze_claim(sentence, article):
    words = tokens(sentence)
    numbers = extract_numbers(sentence)
    entities = extract_entities(sentence)

    score = 0.20
    score += 0.12 if len(words) >= 8 else 0
    score += 0.10 if numbers else 0
    score += 0.10 if entities else 0
    score += 0.10 if article["domain"] else 0
    score += 0.10 if len(sentence) >= 80 else 0
    score += 0.08 if words.intersection(INDICATORS) else 0

    return {
        "id": stable_id(article["id"] + normalize(sentence)),
        "article_id": article["id"],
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
            raise ValueError("Invalid feed configuration")

        feeds = []

        for item in data:
            if isinstance(item, str):
                item = {"name": get_domain(item), "url": item}

            if not isinstance(item, dict):
                continue

            url = item.get("url") or item.get("feed_url")

            if not isinstance(url, str):
                continue

            if not url.startswith(("http://", "https://")):
                continue

            feeds.append({
                "name": str(item.get("name") or get_domain(url)),
                "url": url
            })

        return feeds or defaults

    except (OSError, ValueError, TypeError) as error:
        print("Feed configuration warning:", str(error))
        return defaults

def child_text(element, names):
    for child in element:
        tag = child.tag.split("}")[-1].lower()
        if tag in names:
            if child.text:
                return child.text.strip()
            href = child.attrib.get("href")
            if href:
                return href.strip()
    return ""

def parse_feed(xml, feed):
    root = ET.fromstring(xml)
    entries = [
        element for element in root.iter()
        if element.tag.split("}")[-1].lower() in ("item", "entry")
    ]

    results = []

    for entry in entries[:MAX_FEED_ENTRIES]:
        title = child_text(entry, {"title"})
        link = child_text(entry, {"link"})
        description = child_text(
            entry,
            {"description", "summary", "encoded", "content"}
        )
        published = child_text(
            entry,
            {"pubdate", "published", "updated", "date"}
        )

        if not title or not link:
            continue

        if not link.startswith(("http://", "https://")):
            continue

        url = canonical_url(link)

        results.append({
            "id": stable_id(url),
            "title": title[:400],
            "url": url,
            "source": feed["name"],
            "domain": get_domain(url),
            "date": extract_date(published),
            "description": clean_html(description)[:MAX_TEXT]
        })

    return results

def load_state():
    if os.path.exists(STATE_PATH):
        try:
            with open(STATE_PATH, encoding="utf-8") as file:
                data = json.load(file)

            return {
                "articles": data.get("articles", {}),
                "claims": data.get("claims", [])
            }
        except Exception as error:
            print("State loading warning:", str(error))

    legacy = {"articles": {}, "claims": []}

    if os.path.exists(OUTPUT_PATH):
        try:
            with open(OUTPUT_PATH, encoding="utf-8") as file:
                old = json.load(file)

            for article in old.get("articles", []):
                url = canonical_url(article.get("url", ""))
                if url:
                    article_id = article.get("id") or stable_id(url)
                    legacy["articles"][article_id] = article

            legacy["claims"] = old.get("claims", [])

            print(
                "Imported existing data:",
                len(legacy["articles"]),
                "articles and",
                len(legacy["claims"]),
                "claims"
            )
        except Exception as error:
            print("Legacy data import warning:", str(error))

    return legacy

def download_article(item):
    text = item["title"] + ". " + item.get("description", "")

    try:
        page = clean_html(fetch(item["url"]))
        if len(page) > len(text):
            text = page[:MAX_TEXT]
    except Exception as error:
        item["fetch_error"] = str(error)[:200]

    item["text"] = text[:MAX_TEXT]
    return item

def collect(state):
    known_urls = {
        canonical_url(article.get("url", ""))
        for article in state["articles"].values()
    }

    candidates = {}
    errors = []
    feeds = load_feeds()

    for feed in feeds:
        try:
            xml = fetch(feed["url"], 1000000)

            for item in parse_feed(xml, feed):
                if item["url"] in known_urls:
                    continue

                candidates[item["id"]] = item

        except Exception as error:
            errors.append({
                "source": feed["name"],
                "error": str(error)[:250]
            })

    new_items = list(candidates.values())[:MAX_NEW_ARTICLES_PER_RUN]

    downloaded = []

    with ThreadPoolExecutor(max_workers=WORKERS) as executor:
        futures = {
            executor.submit(download_article, item): item
            for item in new_items
        }

        for future in as_completed(futures):
            try:
                downloaded.append(future.result())
            except Exception as error:
                item = futures[future]
                errors.append({
                    "source": item["source"],
                    "error": str(error)[:250]
                })

    new_articles = []

    for item in downloaded:
        article = {
            "id": item["id"],
            "title": item["title"],
            "url": item["url"],
            "source": item["source"],
            "domain": item["domain"],
            "date": item["date"],
            "first_seen": datetime.now(timezone.utc).isoformat()
        }

        state["articles"][article["id"]] = article
        new_articles.append((article, item["text"]))

    return new_articles, errors, len(feeds), len(candidates)

def compare_claims(claims):
    index = defaultdict(list)
    claim_map = {claim["id"]: claim for claim in claims}
    candidate_pairs = set()

    for claim in claims:
        claim["matches"] = []
        claim["decision"] = "review_required"
        claim["reason"] = "Awaiting comparison with independent sources"

        words = tokens(claim["text"])
        useful = {
            word for word in words
            if len(word) >= 4
        }

        for word in useful:
            for previous_id in index[word]:
                if previous_id == claim["id"]:
                    continue

                previous = claim_map[previous_id]

                if previous["domain"] == claim["domain"]:
                    continue

                pair = tuple(sorted((claim["id"], previous_id)))
                candidate_pairs.add(pair)

                if len(candidate_pairs) >= MAX_COMPARISON_CANDIDATES:
                    break

            index[word].append(claim["id"])

            if len(candidate_pairs) >= MAX_COMPARISON_CANDIDATES:
                break

        if len(candidate_pairs) >= MAX_COMPARISON_CANDIDATES:
            break

    comparisons = []

    for first_id, second_id in candidate_pairs:
        first = claim_map[first_id]
        second = claim_map[second_id]

        a = tokens(first["text"])
        b = tokens(second["text"])

        if not a or not b:
            continue

        similarity = len(a & b) / len(a | b)

        first_entities = {
            normalize(entity) for entity in first.get("entities", [])
        }
        second_entities = {
            normalize(entity) for entity in second.get("entities", [])
        }

        shared_entities = first_entities & second_entities
        same_numbers = set(first.get("numbers", [])) == set(second.get("numbers", []))
        opposite = first.get("negated", False) != second.get("negated", False)

        related = bool(shared_entities) or similarity >= 0.48

        if not related or similarity < 0.30:
            continue

        conflict = (
            opposite and similarity >= 0.35
        ) or (
            not same_numbers
            and bool(first.get("numbers"))
            and bool(second.get("numbers"))
            and similarity >= 0.48
            and bool(shared_entities)
        )

        if conflict:
            status = "potential_contradiction"

            if opposite:
                reason = "Different polarity detected in similar claims"
            else:
                reason = "Different numerical information detected for a shared entity"

            first["decision"] = "flagged"
            second["decision"] = "flagged"
            first["reason"] = reason
            second["reason"] = reason

        elif similarity >= 0.58 and same_numbers and related:
            status = "similar_claim"
            reason = "Similar statements found in independent domains"

            for claim in (first, second):
                if claim["decision"] != "flagged":
                    claim["decision"] = "corroborated"
                    claim["reason"] = reason

        else:
            continue

        first["matches"].append(second_id)
        second["matches"].append(first_id)

        comparisons.append({
            "id": stable_id(first_id + second_id),
            "first": first_id,
            "second": second_id,
            "similarity": round(similarity, 3),
            "shared_entities": sorted(shared_entities),
            "status": status,
            "reason": reason
        })

    comparisons.sort(
        key=lambda item: (
            item["status"] == "potential_contradiction",
            item["similarity"]
        ),
        reverse=True
    )

    for claim in claims:
        claim["matches"] = claim["matches"][:10]

    return comparisons[:MAX_COMPARISONS_OUTPUT]

def main():
    now = datetime.now(timezone.utc).isoformat()
    state = load_state()

    new_articles, errors, feed_count, discovered = collect(state)

    new_claims = []

    for article, text in new_articles:
        temporary = dict(article)
        temporary["text"] = text

        for sentence in extract_claims(temporary):
            new_claims.append(analyze_claim(sentence, article))

    existing_ids = {
        claim.get("id") for claim in state["claims"]
    }

    for claim in new_claims:
        if claim["id"] not in existing_ids:
            state["claims"].append(claim)
            existing_ids.add(claim["id"])

    state["articles"] = {
        article_id: article
        for article_id, article in state["articles"].items()
        if date_is_recent(article.get("date") or article.get("first_seen"))
    }

    valid_article_ids = set(state["articles"])

    state["claims"] = [
        claim for claim in state["claims"]
        if claim.get("article_id") in valid_article_ids
        and date_is_recent(claim.get("date"))
    ]

    state["articles"] = dict(
        list(state["articles"].items())[-MAX_STORED_ARTICLES:]
    )

    state["claims"] = state["claims"][-MAX_STORED_CLAIMS:]

    valid_claim_ids = {
        claim["id"] for claim in state["claims"]
    }

    comparisons = compare_claims(state["claims"])

    articles = list(state["articles"].values())

    result = {
        "generated_at": now,
        "engine": "DPWM Intelligence",
        "engine_version": "2.0.0",
        "external_ai": False,
        "collection_mode": "incremental",
        "feeds_checked": feed_count,
        "new_articles_this_run": len(new_articles),
        "articles_analyzed": len(articles),
        "claims_extracted": len(state["claims"]),
        "comparisons": len(comparisons),
        "potential_contradictions": sum(
            item["status"] == "potential_contradiction"
            for item in comparisons
        ),
        "articles": articles,
        "claims": state["claims"],
        "comparisons_data": comparisons,
        "collection_errors": errors
    }

    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    os.makedirs(ROOT + "/public", exist_ok=True)
    os.makedirs(ROOT + "/reports", exist_ok=True)

    with open(STATE_PATH, "w", encoding="utf-8") as file:
        json.dump(state, file, ensure_ascii=False, separators=(",", ":"))

    with open(OUTPUT_PATH, "w", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)

    with open(REPORT_PATH, "w", encoding="utf-8") as file:
        json.dump({
            "generated_at": now,
            "feeds_checked": feed_count,
            "feed_entries_discovered": discovered,
            "new_articles": len(new_articles),
            "total_articles": len(articles),
            "new_claims": len(new_claims),
            "total_claims": len(state["claims"]),
            "comparisons": len(comparisons),
            "potential_contradictions": result["potential_contradictions"],
            "errors": errors
        }, file, ensure_ascii=False, indent=2)

    print(json.dumps({
        "feeds_checked": feed_count,
        "feed_entries_discovered": discovered,
        "new_articles": len(new_articles),
        "total_articles": len(articles),
        "new_claims": len(new_claims),
        "total_claims": len(state["claims"]),
        "comparisons": len(comparisons),
        "potential_contradictions": result["potential_contradictions"],
        "errors": len(errors)
    }, indent=2))

if __name__ == "__main__":
    main()
