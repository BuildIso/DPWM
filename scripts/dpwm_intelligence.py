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
from collections import defaultdict
from email.utils import parsedate_to_datetime

ROOT = "site/data"
STATE_PATH = ".dpwm/intelligence_state.json"
OUTPUT_PATH = ROOT + "/public/intelligence.json"
REPORT_PATH = ROOT + "/reports/latest-collection.json"

MAX_TEXT = 24000
MAX_FEED_BYTES = 4000000
MAX_FEED_ENTRIES = 500
MAX_NEW_ARTICLES_PER_RUN = 10000
MAX_STORED_ARTICLES = 100000
MAX_STORED_CLAIMS = 250000
MAX_COMPARISON_CANDIDATES = 200000
MAX_COMPARISON_CANDIDATES_PER_CLAIM = 80
MAX_COMPARISONS_OUTPUT = 50000
RETENTION_DAYS = 365
FEED_WORKERS = 24
ARTICLE_WORKERS = 24

HEADERS = {
    "User-Agent": "DPWM-ResearchBot/3.0 (+https://github.com/BuildIso/DPWM)",
    "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, text/html, */*"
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
o os as um uma uns umas e ou mas se em no na nos nas dos das
do da de para por com sem sobre entre foi foram será ser está estão
es son fue fueron una uno los las del al en por para con sin
y pero como desde hasta entre sobre sus ellos ellas
le les des du de la et est sont dans pour avec sans sur
il elle ils elles un une aux au par pas plus cette ces
""".split())

INDICATORS = set("""
said says reported according confirmed announced claims found
shows revealed denied stated declared warned estimated expects
believes suggests indicates proves discovered identified
will has have was were is are remains becomes reached increased
decreased caused signed approved rejected killed injured
according confirmed announced claimed stated reported
selon confirme confirmee annoncé annonce affirme indique
déclaré declare estime estimee révèle revele avertit
serait sera sont est était auraient aurait ont a été
dijo dice informó informóse según confirmó anunció afirmó
declaró indicó reveló advirtió encontró descubrió
disse diz informou segundo confirmou anunciou afirmou
declarou indicou revelou alertou descobriu
sagte erklärt berichtete laut bestätigte kündigte
erklärte behauptete zeigte warnte fand entdeckt
""".split())

NEGATIONS = {
    "not", "no", "never", "neither", "without", "denies",
    "denied", "false", "incorrect", "non", "aucun", "aucune",
    "jamais", "sans", "nie", "pas", "nicht", "kein", "keine",
    "nunca", "sin", "ningun", "ninguna", "no", "sem", "nenhum",
    "nenhuma", "nicht", "kein", "keine"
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
    "netherlands": [52.1, 5.3],
    "indonesia": [-0.8, 113.9],
    "philippines": [12.8, 121.8],
    "vietnam": [14.0, 108.0],
    "pakistan": [30.4, 69.3],
    "afghanistan": [33.9, 67.7],
    "bangladesh": [23.7, 90.3],
    "argentina": [-38.4, -63.6],
    "chile": [-35.7, -71.5],
    "colombia": [4.5, -74.3],
    "peru": [-9.2, -75.0],
    "venezuela": [6.4, -66.6],
    "nigeria": [9.0, 8.6],
    "ghana": [7.9, -1.0],
    "morocco": [31.8, -7.1],
    "algeria": [28.0, 1.6],
    "tunisia": [33.9, 9.5],
    "libya": [26.3, 17.2],
    "new zealand": [-40.9, 174.8],
    "ireland": [53.1, -8.0],
    "belgium": [50.5, 4.5],
    "switzerland": [46.8, 8.2],
    "austria": [47.5, 14.5],
    "greece": [39.0, 22.0],
    "portugal": [39.4, -8.2],
    "denmark": [56.0, 9.5],
    "finland": [64.0, 26.0]
}

class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg", "nav", "footer", "header"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg", "nav", "footer", "header"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.parts.append(data.strip())

def clean_html(value):
    parser = TextExtractor()
    try:
        parser.feed(value or "")
        return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()
    except Exception:
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", value or "")).strip()

def fetch(url, limit=MAX_TEXT, timeout=20):
    request = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read(limit)
        charset = response.headers.get_content_charset() or "utf-8"
        return data.decode(charset, "replace")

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
            "ref", "source", "campaign", "output"
        }
        query = [
            (key, value)
            for key, value in urllib.parse.parse_qsl(parsed.query)
            if not key.lower().startswith("utm_")
            and key.lower() not in tracking
        ]
        host = parsed.netloc.lower()
        if host.startswith("www."):
            host = host[4:]
        path = parsed.path.rstrip("/") or "/"
        return urllib.parse.urlunsplit((
            parsed.scheme.lower(),
            host,
            path,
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
    return results[:25]

def extract_numbers(text):
    pattern = r"(?<!\w)\d+(?:[.,]\d+)?\s*(?:%|percent|million|billion|thousand|km|people|deaths|casualties|millions|milliards|millón|millones|mil millones)?"
    values = re.findall(pattern, text.lower())
    return sorted({
        re.sub(r"\s+", "", value.replace(",", "."))
        for value in values
    })

def polarity(text):
    words = set(normalize(text).split())
    return -1 if words.intersection(NEGATIONS) else 1

def split_sentences(text):
    text = re.sub(r"\s+", " ", text or "")
    return [
        part.strip()
        for part in re.split(r"(?<=[.!?])\s+(?=[A-ZÀ-ÖØ-Þ0-9])|(?<=[.!?])\s+(?=[a-zà-öø-ÿ])", text)
        if len(part.strip()) >= 35
    ]

def extract_claims(article):
    sentences = split_sentences(article["text"])
    selected = []

    for sentence in sentences:
        if len(sentence) > 900:
            continue

        words = tokens(sentence)

        if len(words) < 7:
            continue

        has_indicator = bool(words.intersection(INDICATORS))
        has_numbers = bool(extract_numbers(sentence))
        has_entities = len(extract_entities(sentence)) >= 1

        if has_indicator or (has_numbers and has_entities):
            selected.append(sentence)

    unique = []
    seen = set()

    for sentence in selected:
        fingerprint = normalize(sentence)
        if fingerprint not in seen:
            seen.add(fingerprint)
            unique.append(sentence)

    return unique[:12]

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
    score += 0.05 if len(words) >= 14 else 0

    return {
        "id": stable_id(article["id"] + normalize(sentence)),
        "article_id": article["id"],
        "text": sentence,
        "source": article["source"],
        "domain": article["domain"],
        "url": article["url"],
        "date": article.get("date", ""),
        "entities": entities,
        "numbers": numbers,
        "negated": polarity(sentence) < 0,
        "location": locate(sentence + " " + article["title"]),
        "confidence": round(min(score, 0.85), 2),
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
        seen = set()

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

            key = canonical_url(url)

            if key in seen:
                continue

            seen.add(key)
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
            if child.text and child.text.strip():
                return child.text.strip()

            href = child.attrib.get("href")
            if href:
                return href.strip()

            if len(child):
                nested = "".join(child.itertext()).strip()
                if nested:
                    return nested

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
            {"pubdate", "published", "updated", "date", "datepublished"}
        )

        if not title or not link:
            continue

        if not link.startswith(("http://", "https://")):
            continue

        key = canonical_url(link)

        results.append({
            "id": stable_id(key),
            "canonical_url": key,
            "title": clean_html(title)[:400],
            "url": link.strip(),
            "source": feed["name"],
            "domain": get_domain(link),
            "date": extract_date(published),
            "description": clean_html(description)[:MAX_TEXT]
        })

    return results

def load_state():
    if os.path.exists(STATE_PATH):
        try:
            with open(STATE_PATH, encoding="utf-8") as file:
                data = json.load(file)

            articles = data.get("articles", {})
            claims = data.get("claims", [])

            if isinstance(articles, list):
                articles = {
                    item.get("id") or stable_id(canonical_url(item.get("url", ""))): item
                    for item in articles
                    if item.get("url")
                }

            if not isinstance(articles, dict):
                articles = {}

            if not isinstance(claims, list):
                claims = []

            return migrate_claims(articles, claims)

        except Exception as error:
            print("State loading warning:", str(error))

    legacy = {"articles": {}, "claims": []}

    if os.path.exists(OUTPUT_PATH):
        try:
            with open(OUTPUT_PATH, encoding="utf-8") as file:
                old = json.load(file)

            now = datetime.now(timezone.utc).isoformat()

            for article in old.get("articles", []):
                url = article.get("url", "")
                if not url:
                    continue

                article_id = article.get("id") or stable_id(canonical_url(url))
                article["id"] = article_id
                article.setdefault("first_seen", now)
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

    return migrate_claims(legacy["articles"], legacy["claims"])

def migrate_claims(articles, claims):
    now = datetime.now(timezone.utc).isoformat()
    url_to_id = {}

    for article_id, article in articles.items():
        url = article.get("url", "")
        if url:
            url_to_id[canonical_url(url)] = article_id
        article.setdefault("id", article_id)
        article.setdefault("first_seen", now)

    migrated = []
    seen = set()

    for claim in claims:
        if not isinstance(claim, dict):
            continue

        claim_url = canonical_url(claim.get("url", ""))
        article_id = claim.get("article_id") or url_to_id.get(claim_url)

        if not article_id and claim_url:
            article_id = url_to_id.get(claim_url)

        if article_id:
            claim["article_id"] = article_id

        if not claim.get("id"):
            claim["id"] = stable_id(
                str(article_id or claim_url) + normalize(claim.get("text", ""))
            )

        claim.setdefault("matches", [])
        claim.setdefault("entities", [])
        claim.setdefault("numbers", [])
        claim.setdefault("decision", "review_required")
        claim.setdefault("reason", "Awaiting comparison with independent sources")
        claim.setdefault("confidence", 0.2)

        if claim["id"] in seen:
            continue

        seen.add(claim["id"])
        migrated.append(claim)

    print("Migrated claims:", len(migrated))
    return {"articles": articles, "claims": migrated}

def download_article(item):
    text = item["title"] + ". " + item.get("description", "")
    error_message = ""

    try:
        page = clean_html(fetch(item["url"], MAX_TEXT * 4))
        if len(page) > len(text):
            text = page[:MAX_TEXT]
    except Exception as error:
        error_message = str(error)[:200]

    item["text"] = text[:MAX_TEXT]
    item["fetch_error"] = error_message
    return item

def fetch_feed(feed):
    try:
        xml = fetch(feed["url"], MAX_FEED_BYTES, timeout=18)
        return parse_feed(xml, feed), None
    except Exception as error:
        return [], {
            "source": feed["name"],
            "url": feed["url"],
            "error": str(error)[:250]
        }

def collect(state):
    known_urls = {
        canonical_url(article.get("url", ""))
        for article in state["articles"].values()
        if article.get("url")
    }

    candidates = {}
    errors = []
    feeds = load_feeds()

    with ThreadPoolExecutor(max_workers=FEED_WORKERS) as executor:
        futures = {
            executor.submit(fetch_feed, feed): feed
            for feed in feeds
        }

        for future in as_completed(futures):
            try:
                entries, error = future.result()

                if error:
                    errors.append(error)

                for item in entries:
                    if item["canonical_url"] in known_urls:
                        continue

                    existing = candidates.get(item["id"])

                    if existing is None:
                        candidates[item["id"]] = item

            except Exception as error:
                feed = futures[future]
                errors.append({
                    "source": feed["name"],
                    "error": str(error)[:250]
                })

    new_items = list(candidates.values())[:MAX_NEW_ARTICLES_PER_RUN]
    downloaded = []

    with ThreadPoolExecutor(max_workers=ARTICLE_WORKERS) as executor:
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

        if item.get("fetch_error"):
            errors.append({
                "source": item["source"],
                "url": item["url"],
                "error": item["fetch_error"]
            })

    return new_articles, errors, len(feeds), len(candidates)

def comparison_similarity(first, second):
    first_words = tokens(first["text"])
    second_words = tokens(second["text"])

    if not first_words or not second_words:
        return 0.0, set()

    shared = first_words & second_words
    union = first_words | second_words
    similarity = len(shared) / max(1, len(union))

    first_entities = {
        normalize(entity) for entity in first.get("entities", [])
    }
    second_entities = {
        normalize(entity) for entity in second.get("entities", [])
    }

    shared_entities = first_entities & second_entities

    if shared_entities:
        similarity = max(similarity, min(0.75, similarity + 0.15))

    return similarity, shared_entities

def compare_claims(claims):
    index = defaultdict(list)
    claim_map = {claim["id"]: claim for claim in claims}
    candidate_pairs = set()

    for claim in claims:
        claim["matches"] = []
        claim["decision"] = "review_required"
        claim["reason"] = "Awaiting comparison with independent sources"

    for claim in claims:
        words = tokens(claim["text"])
        useful = {
            word for word in words
            if len(word) >= 4
        }

        possible = set()

        for word in useful:
            for previous_id in index[word][-MAX_COMPARISON_CANDIDATES_PER_CLAIM:]:
                previous = claim_map.get(previous_id)

                if not previous:
                    continue

                if previous.get("domain") == claim.get("domain"):
                    continue

                possible.add(previous_id)

        ranked = []

        for previous_id in possible:
            previous = claim_map[previous_id]
            similarity, shared_entities = comparison_similarity(claim, previous)

            if similarity >= 0.22 or shared_entities:
                ranked.append((similarity, previous_id))

        ranked.sort(reverse=True)

        for similarity, previous_id in ranked[:MAX_COMPARISON_CANDIDATES_PER_CLAIM]:
            pair = tuple(sorted((claim["id"], previous_id)))
            if pair not in candidate_pairs:
                candidate_pairs.add(pair)

            if len(candidate_pairs) >= MAX_COMPARISON_CANDIDATES:
                break

        for word in useful:
            index[word].append(claim["id"])

        if len(candidate_pairs) >= MAX_COMPARISON_CANDIDATES:
            break

    comparisons = []

    for first_id, second_id in candidate_pairs:
        first = claim_map[first_id]
        second = claim_map[second_id]

        similarity, shared_entities = comparison_similarity(first, second)

        first_numbers = set(first.get("numbers", []))
        second_numbers = set(second.get("numbers", []))
        numbers_differ = bool(first_numbers and second_numbers and first_numbers != second_numbers)
        opposite = first.get("negated", False) != second.get("negated", False)

        related = bool(shared_entities) or similarity >= 0.40

        if not related:
            continue

        conflict = (
            opposite and similarity >= 0.35
        ) or (
            numbers_differ
            and similarity >= 0.42
            and bool(shared_entities)
        )

        if conflict:
            status = "potential_contradiction"

            if opposite:
                reason = "Different polarity detected in related claims"
            else:
                reason = "Different numerical information detected for a shared entity"

            first["decision"] = "flagged"
            second["decision"] = "flagged"
            first["reason"] = reason
            second["reason"] = reason

        elif similarity >= 0.52 and shared_entities:
            status = "similar_claim"
            reason = "Related statements detected across independent domains"

            for claim in (first, second):
                if claim["decision"] != "flagged":
                    claim["decision"] = "corroborated"
                    claim["reason"] = reason

        else:
            continue

        if second_id not in first["matches"]:
            first["matches"].append(second_id)

        if first_id not in second["matches"]:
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
        claim["matches"] = claim["matches"][:15]

    return comparisons[:MAX_COMPARISONS_OUTPUT]

def atomic_json(path, data, indent=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = path + ".tmp"

    with open(temporary, "w", encoding="utf-8") as file:
        json.dump(
            data,
            file,
            ensure_ascii=False,
            indent=indent,
            separators=None if indent else (",", ":")
        )
        file.flush()
        os.fsync(file.fileno())

    os.replace(temporary, path)

def main():
    started = datetime.now(timezone.utc)
    now = started.isoformat()
    state = load_state()

    previous_article_count = len(state["articles"])
    previous_claim_count = len(state["claims"])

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

    added_claims = 0

    for claim in new_claims:
        if claim["id"] not in existing_ids:
            state["claims"].append(claim)
            existing_ids.add(claim["id"])
            added_claims += 1

    current_time = datetime.now(timezone.utc)
    cutoff = current_time - timedelta(days=RETENTION_DAYS)

    state["articles"] = {
        article_id: article
        for article_id, article in state["articles"].items()
        if date_is_recent(article.get("first_seen") or article.get("date"))
    }

    valid_article_ids = set(state["articles"])
    article_seen = {
        article_id: article.get("first_seen") or article.get("date", "")
        for article_id, article in state["articles"].items()
    }

    retained_claims = []

    for claim in state["claims"]:
        article_id = claim.get("article_id")
        seen_date = article_seen.get(article_id) or claim.get("date", "")

        if article_id and article_id not in valid_article_ids:
            continue

        if date_is_recent(seen_date):
            retained_claims.append(claim)

    state["claims"] = retained_claims

    if len(state["articles"]) > MAX_STORED_ARTICLES:
        ordered_articles = sorted(
            state["articles"].items(),
            key=lambda item: item[1].get("first_seen", "")
        )
        state["articles"] = dict(ordered_articles[-MAX_STORED_ARTICLES:])

    if len(state["claims"]) > MAX_STORED_CLAIMS:
        valid_ids = set(state["articles"])
        ordered_claims = sorted(
            state["claims"],
            key=lambda claim: (
                article_seen.get(claim.get("article_id", ""), ""),
                claim.get("date", "")
            )
        )
        state["claims"] = ordered_claims[-MAX_STORED_CLAIMS:]

    comparisons = compare_claims(state["claims"])
    articles = list(state["articles"].values())

    contradictions = sum(
        item["status"] == "potential_contradiction"
        for item in comparisons
    )

    result = {
        "generated_at": now,
        "engine": "DPWM Intelligence",
        "engine_version": "3.0.0",
        "external_ai": False,
        "collection_mode": "incremental",
        "feeds_checked": feed_count,
        "feed_entries_discovered": discovered,
        "new_articles_this_run": len(new_articles),
        "articles_analyzed": len(articles),
        "claims_extracted": len(state["claims"]),
        "new_claims_this_run": added_claims,
        "comparisons": len(comparisons),
        "potential_contradictions": contradictions,
        "articles": articles,
        "claims": state["claims"],
        "comparisons_data": comparisons,
        "collection_errors": errors
    }

    report = {
        "generated_at": now,
        "feeds_checked": feed_count,
        "feed_entries_discovered": discovered,
        "new_articles": len(new_articles),
        "total_articles": len(articles),
        "previous_articles": previous_article_count,
        "new_claims": added_claims,
        "total_claims": len(state["claims"]),
        "previous_claims": previous_claim_count,
        "comparisons": len(comparisons),
        "potential_contradictions": contradictions,
        "errors": len(errors),
        "error_details": errors
    }

    atomic_json(STATE_PATH, state)
    atomic_json(OUTPUT_PATH, result, indent=2)
    atomic_json(REPORT_PATH, report, indent=2)

    print(json.dumps({
        "feeds_checked": feed_count,
        "feed_entries_discovered": discovered,
        "new_articles": len(new_articles),
        "total_articles": len(articles),
        "new_claims": added_claims,
        "total_claims": len(state["claims"]),
        "comparisons": len(comparisons),
        "potential_contradictions": contradictions,
        "errors": len(errors),
        "duration_seconds": round(
            (datetime.now(timezone.utc) - started).total_seconds(),
            2
        )
    }, indent=2))

if __name__ == "__main__":
    main()
