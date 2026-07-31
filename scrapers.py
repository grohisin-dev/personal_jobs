import re
import ssl
import json
import os
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from html import unescape
from pathlib import Path
from datetime import datetime, timezone
from html.parser import HTMLParser

SEARCH_URL = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
SEARCH_QUERIES = (
    "Angular",
    "Angular Developer",
    "Angular Engineer",
    "Frontend Engineer",
    "Front-End Developer",
    "UI Engineer",
    "Full Stack Angular",
    "TypeScript Angular",
    "Java Angular",
    ".NET Angular",
)
ENGINEERING_TITLE = re.compile(
    r"developer|engineer|frontend|front-end|front end|ui\b|full.?stack|software|programmer",
    re.I,
)
GREENHOUSE_BOARDS = {
    "Postman": "postman",
    "Thoughtworks": "thoughtworks",
    "PhonePe": "phonepe",
    "Groww": "groww",
    "Slice": "slice",
    "InMobi": "inmobi",
    "HackerRank": "hackerrank",
    "Elastic": "elastic",
    "MongoDB": "mongodb",
    "Rubrik": "rubrik",
    "Stripe": "stripe",
    "Twilio": "twilio",
    "Samsara": "samsara",
    "Udemy": "udemy",
    "Cloudflare": "cloudflare",
    "Datadog": "datadog",
    "Okta": "okta",
    "Mixpanel": "mixpanel",
    "Amplitude": "amplitude",
}


def tls_context():
    """Use the OS bundle when framework-installed Python lacks its own CA file."""
    system_bundle = Path("/etc/ssl/cert.pem")
    return ssl.create_default_context(cafile=system_bundle if system_bundle.exists() else None)


def _clean(value):
    return re.sub(r"\s+", " ", value or "").strip()


def text_from_html(value):
    return _clean(unescape(re.sub(r"<[^>]+>", " ", value or "")))


def extract_experience(text):
    """Return the strongest explicit experience requirement found in the text."""
    text = text_from_html(text).lower()
    range_pattern = r"\b(\d{1,2})\s*(?:-|–|—|to)\s*(\d{1,2})\s*(?:\+\s*)?(?:years?|yrs?)\b"
    ranges = [(int(a), int(b)) for a, b in re.findall(range_pattern, text)
              if int(a) <= int(b) <= 30]
    text_without_ranges = re.sub(range_pattern, " ", text)
    singles = [int(value) for value in re.findall(
        r"\b(\d{1,2})\s*\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:professional\s+|relevant\s+|hands[- ]on\s+)?experience\b",
        text_without_ranges,
    ) if int(value) <= 30]
    candidates = [(low, high) for low, high in ranges] + [(value, None) for value in singles]
    return max(candidates, key=lambda item: item[0]) if candidates else (None, None)


def is_relevant_angular_role(title, description=""):
    """Keep engineering roles that explicitly mention Angular in the title or body."""
    searchable = f"{title} {text_from_html(description)}"
    return bool(re.search(r"\bangular(?:\.js|js)?\b", searchable, re.I)
                and ENGINEERING_TITLE.search(title or ""))


def fetch_text(url, headers=None):
    request_headers = {"User-Agent": "Mozilla/5.0 (compatible; AngularJobsIndia/1.2)"}
    request_headers.update(headers or {})
    request = urllib.request.Request(url, headers=request_headers)
    with urllib.request.urlopen(request, timeout=15, context=tls_context()) as response:
        return response.read().decode("utf-8", errors="replace")


class LinkedInCardsParser(HTMLParser):
    """Extracts only public job-card fields; does not access logged-in pages."""

    def __init__(self):
        super().__init__()
        self.jobs, self.card, self.capture, self.buffer = [], None, None, []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "")
        if self.card is None and "base-card" in classes:
            self.card = {"external_id": "", "title": "", "company": "", "location": "", "posted_at": None, "url": ""}
        if not self.card:
            return
        if tag == "a" and "base-card__full-link" in classes:
            self.card["url"] = attrs.get("href", "").split("?")[0]
            match = re.search(r"-(\d+)$", self.card["url"])
            if match:
                self.card["external_id"] = match.group(1)
        fields = {
            "base-search-card__title": "title",
            "base-search-card__subtitle": "company",
            "job-search-card__location": "location",
        }
        for class_name, field in fields.items():
            if class_name in classes:
                self.capture, self.buffer = field, []
        if tag == "time":
            self.card["posted_at"] = attrs.get("datetime")

    def handle_data(self, data):
        if self.capture:
            self.buffer.append(data)

    def handle_endtag(self, tag):
        if self.capture and tag in ("h3", "h4", "span", "a"):
            self.card[self.capture] = _clean("".join(self.buffer))
            self.capture, self.buffer = None, []
        if tag == "li" and self.card:
            if self.card["external_id"] and self.card["title"]:
                self.jobs.append(self.card)
            self.card = None


def fetch_linkedin(queries=SEARCH_QUERIES, location="India", pages_per_query=1):
    jobs = []
    for search_query in queries:
        for page in range(pages_per_query):
            params = urllib.parse.urlencode({
                "keywords": search_query,
                "location": location,
                "geoId": "102713980",
                "f_TPR": "r2592000",
                "start": page * 10,
            })
            html = fetch_text(f"{SEARCH_URL}?{params}")
            parser = LinkedInCardsParser()
            parser.feed(html)
            if not parser.jobs:
                break
            jobs.extend(parser.jobs)
    scraped_at = datetime.now(timezone.utc).isoformat()
    jobs = list({job["external_id"]: job for job in jobs}.values())

    def enrich(job):
        description = ""
        try:
            description = text_from_html(fetch_text(
                f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job['external_id']}"
            ))
        except Exception:
            pass
        experience_min, experience_max = extract_experience(description)
        if not is_relevant_angular_role(job["title"], description):
            return None
        return dict(job, source="LinkedIn", description=description,
                    experience_min=experience_min, experience_max=experience_max,
                    scraped_at=scraped_at)

    with ThreadPoolExecutor(max_workers=8) as pool:
        return [job for job in pool.map(enrich, jobs) if job]


def fetch_greenhouse():
    """Read direct employer job boards and retain Angular roles located in India."""
    results, scraped_at = [], datetime.now(timezone.utc).isoformat()
    for company, board in GREENHOUSE_BOARDS.items():
        payload = json.loads(fetch_text(
            f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true"
        ))
        for item in payload.get("jobs", []):
            title = item.get("title", "")
            description = text_from_html(item.get("content", ""))
            location = (item.get("location") or {}).get("name", "")
            if not is_relevant_angular_role(title, description) or not re.search(r"\bindia\b|bengaluru|bangalore|hyderabad|pune|chennai|mumbai|gurugram|gurgaon|noida", location, re.I):
                continue
            experience_min, experience_max = extract_experience(description)
            results.append({
                "source": "Company careers",
                "external_id": f"{board}:{item['id']}",
                "title": title,
                "company": company,
                "location": location,
                "posted_at": (item.get("updated_at") or "")[:10] or None,
                "url": item.get("absolute_url", ""),
                "description": description,
                "experience_min": experience_min,
                "experience_max": experience_max,
                "scraped_at": scraped_at,
            })
    return results


def fetch_remoteok():
    """Add globally remote Angular engineering roles from Remote OK's public feed."""
    payload = json.loads(fetch_text("https://remoteok.com/api?tag=angular"))
    results, scraped_at = [], datetime.now(timezone.utc).isoformat()
    for item in payload:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        title = text_from_html(item.get("position", ""))
        description = text_from_html(item.get("description", ""))
        if not is_relevant_angular_role(title, description):
            continue
        experience_min, experience_max = extract_experience(description)
        results.append({
            "source": "Remote OK",
            "external_id": str(item["id"]),
            "title": title,
            "company": text_from_html(item.get("company", "")),
            "location": text_from_html(item.get("location", "")) or "Remote worldwide",
            "posted_at": (item.get("date") or "")[:10] or None,
            "url": item.get("apply_url") or item.get("url", ""),
            "description": description,
            "experience_min": experience_min,
            "experience_max": experience_max,
            "scraped_at": scraped_at,
        })
    return results


def fetch_job_listings_api():
    """Search a broad, normalized index of direct ATS listings when a key is configured."""
    api_key = os.environ.get("JLA_API_KEY", "").strip()
    if not api_key:
        return []
    results, scraped_at = [], datetime.now(timezone.utc).isoformat()
    def search(search_query):
        params = urllib.parse.urlencode({"title": search_query, "country": "IN", "limit": 100})
        return json.loads(fetch_text(
            f"https://api.joblistingsapi.com/v1/jobs?{params}",
            {"X-API-Key": api_key, "Accept": "application/json"},
        )).get("jobs", [])

    with ThreadPoolExecutor(max_workers=5) as pool:
        items = [item for page in pool.map(search, SEARCH_QUERIES) for item in page]
    for item in {str(item.get("id")): item for item in items if item.get("id")}.values():
        if item.get("status") not in (None, "active"):
            continue
        location_data = item.get("location") or {}
        location = location_data.get("raw", "") if isinstance(location_data, dict) else str(location_data)
        description = text_from_html(item.get("description_html", ""))
        if not is_relevant_angular_role(item.get("title", ""), description):
            continue
        experience_min, experience_max = extract_experience(description)
        results.append({
            "source": f"Direct ATS · {item.get('source', 'employer')}",
            "external_id": f"jla:{item['id']}",
            "title": item.get("title", ""),
            "company": item.get("company", ""),
            "location": location or "India",
            "posted_at": (item.get("listed_at") or item.get("created_at") or "")[:10] or None,
            "url": item.get("url", ""),
            "description": description,
            "experience_min": experience_min,
            "experience_max": experience_max,
            "scraped_at": scraped_at,
        })
    return results


def fetch_all_sources():
    jobs, errors = [], []
    sources = (("Direct ATS index", fetch_job_listings_api),
               ("Company careers", fetch_greenhouse),
               ("Remote OK", fetch_remoteok),
               ("LinkedIn", fetch_linkedin))
    with ThreadPoolExecutor(max_workers=len(sources)) as pool:
        futures = [(name, pool.submit(fetcher)) for name, fetcher in sources]
        for name, future in futures:
            try:
                jobs.extend(future.result())
            except Exception as exc:
                errors.append(f"{name}: {exc}")
    if not jobs and errors:
        raise RuntimeError("; ".join(errors))
    return jobs, errors
