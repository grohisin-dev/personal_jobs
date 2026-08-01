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
LEVER_BOARDS = {
    "CSC Generation": "cscgeneration-2",
    "Zeta": "zeta",
}
ASHBY_BOARDS = {
    "Certa": "certa",
    "Deel": "deel",
    "Gradera": "gradera",
    "Reo.Dev": "reo-dev",
    "Sarvam": "sarvam",
    "Supabase": "supabase",
    "Weave": "weave",
}
INDIA_LOCATION = re.compile(
    r"\bindia\b|bengaluru|bangalore|hyderabad|pune|chennai|mumbai|gurugram|gurgaon|noida|delhi|kolkata|ahmedabad|jaipur|kochi|cochin",
    re.I,
)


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


def is_india_eligible(location, description=""):
    """Accept India locations and remote roles explicitly open to India/APAC/worldwide."""
    location = text_from_html(location)
    if INDIA_LOCATION.search(location):
        return True
    if re.search(r"remote", location, re.I):
        return bool(re.search(r"\bindia\b|\bapac\b|\basia\b|worldwide|global", description, re.I))
    return False


def normalize_public_job(source, external_id, title, company, location, posted_at,
                         url, description, scraped_at):
    if not external_id or not url or not is_relevant_angular_role(title, description):
        return None
    if not is_india_eligible(location, description):
        return None
    experience_min, experience_max = extract_experience(description)
    return {
        "source": source,
        "external_id": str(external_id),
        "title": text_from_html(title),
        "company": text_from_html(company),
        "location": text_from_html(location) or "India / Remote",
        "posted_at": (posted_at or "")[:10] or None,
        "url": url,
        "description": text_from_html(description),
        "experience_min": experience_min,
        "experience_max": experience_max,
        "scraped_at": scraped_at,
    }


def dedupe_jobs(jobs):
    """Prefer direct employer sources for jobs sharing a normalized application URL."""
    unique = {}
    priority = {"Company careers": 0, "Lever": 0, "Ashby": 0, "LinkedIn": 2, "Remote OK": 2}
    for job in sorted(jobs, key=lambda value: priority.get(value.get("source"), 1)):
        parsed = urllib.parse.urlsplit(job.get("url", ""))
        query = urllib.parse.urlencode([
            (key, value) for key, value in urllib.parse.parse_qsl(parsed.query)
            if not key.lower().startswith("utm_") and key.lower() not in {
                "source", "lever-origin", "lever-source", "gh_src",
            }
        ])
        url_key = urllib.parse.urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip("/"), query, ""))
        fallback = "|".join(_clean(str(job.get(field, ""))).lower() for field in ("title", "company", "location"))
        unique.setdefault(url_key or fallback, job)
    return list(unique.values())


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


def fetch_lever():
    """Read public Lever postings for seeded employers without an API key."""
    scraped_at, results, failures = datetime.now(timezone.utc).isoformat(), [], 0
    for company, board in LEVER_BOARDS.items():
        try:
            payload = json.loads(fetch_text(
                f"https://api.lever.co/v0/postings/{board}?mode=json"
            ))
        except Exception:
            failures += 1
            continue
        for item in payload:
            categories = item.get("categories") or {}
            description = " ".join(filter(None, [
                item.get("descriptionPlain", ""),
                *(entry.get("content", "") for entry in item.get("lists", [])),
                item.get("additionalPlain", ""),
            ]))
            job = normalize_public_job(
                "Lever", item.get("id"), item.get("text", ""), company,
                categories.get("location", ""),
                datetime.fromtimestamp(item["createdAt"] / 1000, timezone.utc).isoformat()
                if item.get("createdAt") else None,
                item.get("applyUrl") or item.get("hostedUrl", ""), description, scraped_at,
            )
            if job:
                results.append(job)
    if failures == len(LEVER_BOARDS):
        raise RuntimeError("All seeded Lever boards failed")
    return results


def fetch_ashby():
    """Read public Ashby job boards for seeded employers without an API key."""
    scraped_at, results, failures = datetime.now(timezone.utc).isoformat(), [], 0
    for company, board in ASHBY_BOARDS.items():
        try:
            payload = json.loads(fetch_text(
                f"https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true"
            ))
        except Exception:
            failures += 1
            continue
        for item in payload.get("jobs", []):
            locations = [item.get("location", "")]
            locations.extend(location.get("location", "") for location in item.get("secondaryLocations", []))
            job = normalize_public_job(
                "Ashby", item.get("id") or item.get("jobUrl"), item.get("title", ""), company,
                " · ".join(filter(None, locations)), item.get("publishedAt"),
                item.get("applyUrl") or item.get("jobUrl", ""), item.get("descriptionHtml", ""), scraped_at,
            )
            if job:
                results.append(job)
    if failures == len(ASHBY_BOARDS):
        raise RuntimeError("All seeded Ashby boards failed")
    return results


class JsonLdParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.capture, self.buffer, self.documents = False, [], []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "script" and attributes.get("type", "").lower() == "application/ld+json":
            self.capture, self.buffer = True, []

    def handle_data(self, data):
        if self.capture:
            self.buffer.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.capture:
            try:
                self.documents.append(json.loads("".join(self.buffer)))
            except json.JSONDecodeError:
                pass
            self.capture, self.buffer = False, []


def extract_jsonld_jobs(html, page_url, scraped_at=None):
    """Extract Schema.org JobPosting objects from a public career page."""
    parser = JsonLdParser()
    parser.feed(html)
    documents = []
    for document in parser.documents:
        if isinstance(document, list):
            documents.extend(document)
        elif isinstance(document, dict) and isinstance(document.get("@graph"), list):
            documents.extend(document["@graph"])
        else:
            documents.append(document)
    results, scraped_at = [], scraped_at or datetime.now(timezone.utc).isoformat()
    for item in documents:
        item_types = item.get("@type", []) if isinstance(item, dict) else []
        if not isinstance(item, dict) or "JobPosting" not in ([item_types] if isinstance(item_types, str) else item_types):
            continue
        organization = item.get("hiringOrganization") or {}
        location_data = item.get("jobLocation") or item.get("applicantLocationRequirements") or {}
        if isinstance(location_data, list):
            location_data = location_data[0] if location_data else {}
        address = location_data.get("address", {}) if isinstance(location_data, dict) else {}
        def address_value(name):
            value = address.get(name, "") if isinstance(address, dict) else ""
            return value.get("name", "") if isinstance(value, dict) else str(value)
        location = " ".join(filter(None, [
            address_value("addressLocality"),
            address_value("addressRegion"),
            address_value("addressCountry"),
            "Remote" if item.get("jobLocationType") == "TELECOMMUTE" else "",
        ]))
        job = normalize_public_job(
            "Company careers", item.get("identifier", {}).get("value") if isinstance(item.get("identifier"), dict) else item.get("identifier") or item.get("url") or page_url,
            item.get("title", ""), organization.get("name", "") if isinstance(organization, dict) else organization,
            location, item.get("datePosted"), item.get("url") or page_url,
            item.get("description", ""), scraped_at,
        )
        if job:
            results.append(job)
    return results


def fetch_seeded_career_pages():
    """Fetch comma-separated public career page URLs configured by the operator."""
    seeds = [url.strip() for url in os.environ.get("CAREER_PAGE_SEEDS", "").split(",") if url.strip()]
    results = []
    for url in seeds[:20]:
        if not url.startswith("https://"):
            continue
        results.extend(extract_jsonld_jobs(fetch_text(url), url))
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
               ("Lever", fetch_lever),
               ("Ashby", fetch_ashby),
               ("Seeded career pages", fetch_seeded_career_pages),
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
    return dedupe_jobs(jobs), errors
