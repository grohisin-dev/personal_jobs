const GREENHOUSE_BOARDS = {
  Postman: "postman", Thoughtworks: "thoughtworks", PhonePe: "phonepe", Groww: "groww",
  Slice: "slice", InMobi: "inmobi", HackerRank: "hackerrank", Elastic: "elastic",
  MongoDB: "mongodb", Rubrik: "rubrik", Stripe: "stripe", Twilio: "twilio",
  Samsara: "samsara", Udemy: "udemy", Cloudflare: "cloudflare", Datadog: "datadog",
  Okta: "okta", Mixpanel: "mixpanel", Amplitude: "amplitude"
};
const LEVER_BOARDS = { "CSC Generation": "cscgeneration-2", Zeta: "zeta" };
const ASHBY_BOARDS = { Certa: "certa", Deel: "deel", Gradera: "gradera", "Reo.Dev": "reo-dev",
  Sarvam: "sarvam", Supabase: "supabase", Weave: "weave" };
const INDIA_LOCATION = /\bindia\b|bengaluru|bangalore|hyderabad|pune|chennai|mumbai|gurugram|gurgaon|noida|delhi|kolkata|ahmedabad|jaipur|kochi|cochin/i;

export const SEARCH_QUERIES = [
  "Angular", "Angular Developer", "Angular Engineer", "Frontend Engineer", "Front-End Developer",
  "UI Engineer", "Full Stack Angular", "TypeScript Angular", "Java Angular", ".NET Angular"
];
const ENGINEERING_TITLE = /developer|engineer|frontend|front-end|front end|ui\b|full.?stack|software|programmer/i;

export function textFromHtml(value = "") {
  return value.replace(/<[^>]+>/g, " ").replace(/&nbsp;/gi, " ").replace(/&amp;/gi, "&")
    .replace(/&lt;/gi, "<").replace(/&gt;/gi, ">").replace(/&quot;/gi, '"')
    .replace(/&#(?:39|x27);/gi, "'").replace(/\s+/g, " ").trim();
}

export function extractExperience(value) {
  const text = textFromHtml(value).toLowerCase();
  const candidates = [];
  const range = /\b(\d{1,2})\s*(?:-|–|—|to)\s*(\d{1,2})\s*(?:\+\s*)?(?:years?|yrs?)\b/g;
  let match;
  while ((match = range.exec(text))) {
    const low = Number(match[1]), high = Number(match[2]);
    if (low <= high && high <= 30) candidates.push([low, high]);
  }
  const withoutRanges = text.replace(range, " ");
  const single = /\b(\d{1,2})\s*\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:professional\s+|relevant\s+|hands[- ]on\s+)?experience\b/g;
  while ((match = single.exec(withoutRanges))) {
    const years = Number(match[1]);
    if (years <= 30) candidates.push([years, null]);
  }
  return candidates.sort((a, b) => b[0] - a[0])[0] || [null, null];
}

export function isRelevantAngularRole(title, description = "") {
  return /\bangular(?:\.js|js)?\b/i.test(`${title || ""} ${textFromHtml(description)}`)
    && ENGINEERING_TITLE.test(title || "");
}

export function isIndiaEligible(location, description = "") {
  const cleanLocation = textFromHtml(location);
  if (INDIA_LOCATION.test(cleanLocation)) return true;
  return /remote/i.test(cleanLocation) && /\bindia\b|\bapac\b|\basia\b|worldwide|global/i.test(description);
}

function normalizePublicJob({ source, externalId, title, company, location, postedAt, url, description, scrapedAt }) {
  if (!externalId || !url || !isRelevantAngularRole(title, description) || !isIndiaEligible(location, description)) return null;
  const [experience_min, experience_max] = extractExperience(description);
  return { source, external_id: String(externalId), title: textFromHtml(title), company: textFromHtml(company),
    location: textFromHtml(location) || "India / Remote", posted_at: postedAt ? String(postedAt).slice(0, 10) : null, url,
    description: textFromHtml(description), experience_min, experience_max, scraped_at: scrapedAt };
}

export function dedupeJobs(jobs) {
  const unique = new Map();
  const priority = { "Company careers": 0, Lever: 0, Ashby: 0, LinkedIn: 2, "Remote OK": 2 };
  for (const job of [...jobs].sort((a, b) => (priority[a.source] ?? 1) - (priority[b.source] ?? 1))) {
    let key;
    try {
      const url = new URL(job.url);
      for (const parameter of [...url.searchParams.keys()]) {
        if (parameter.toLowerCase().startsWith("utm_") || ["source", "lever-origin", "lever-source", "gh_src"].includes(parameter.toLowerCase())) url.searchParams.delete(parameter);
      }
      url.hash = "";
      url.pathname = url.pathname.replace(/\/$/, "");
      key = url.toString();
    }
    catch { key = [job.title, job.company, job.location].map(value => textFromHtml(value).toLowerCase()).join("|"); }
    if (!unique.has(key)) unique.set(key, job);
  }
  return [...unique.values()];
}

async function getText(url, headers = {}) {
  const response = await fetch(url, { headers: { "User-Agent": "AngleJobs/2.0", ...headers } });
  if (!response.ok) throw new Error(`${new URL(url).hostname}: HTTP ${response.status}`);
  return response.text();
}

export function parseLinkedInCards(html) {
  const jobs = [];
  for (const block of html.match(/<li\b[\s\S]*?<\/li>/gi) || []) {
    const url = block.match(/base-card__full-link[^>]+href=["']([^"']+)/i)?.[1]?.split("?")[0] || "";
    const externalId = url.match(/-(\d+)$/)?.[1];
    const field = className => textFromHtml(block.match(new RegExp(`<[^>]+${className}[^>]*>([\\s\\S]*?)<\\/[^>]+>`, "i"))?.[1]);
    const title = field("base-search-card__title");
    if (externalId && title) jobs.push({
      external_id: externalId, title, company: field("base-search-card__subtitle"),
      location: field("job-search-card__location"), posted_at: block.match(/<time[^>]+datetime=["']([^"']+)/i)?.[1] || null, url
    });
  }
  return jobs;
}

async function fetchLinkedIn() {
  const found = [];
  const searches = await Promise.allSettled(SEARCH_QUERIES.map(async keywords => {
    const query = new URLSearchParams({ keywords, location: "India", geoId: "102713980", f_TPR: "r2592000", start: "0" });
    return parseLinkedInCards(await getText(`https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?${query}`));
  }));
  for (const result of searches) if (result.status === "fulfilled") found.push(...result.value);
  const unique = [...new Map(found.map(job => [job.external_id, job])).values()];
  const scrapedAt = new Date().toISOString();
  const enriched = await Promise.all(unique.map(async job => {
    let description = "";
    try { description = textFromHtml(await getText(`https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/${job.external_id}`)); } catch {}
    const [experience_min, experience_max] = extractExperience(description);
    return isRelevantAngularRole(job.title, description)
      ? { ...job, source: "LinkedIn", description, experience_min, experience_max, scraped_at: scrapedAt }
      : null;
  }));
  return enriched.filter(Boolean);
}

async function fetchGreenhouse() {
  const scrapedAt = new Date().toISOString();
  const boards = await Promise.allSettled(Object.entries(GREENHOUSE_BOARDS).map(async ([company, board]) => {
    const payload = JSON.parse(await getText(`https://boards-api.greenhouse.io/v1/boards/${board}/jobs?content=true`));
    return (payload.jobs || []).flatMap(item => {
      const title = item.title || "", description = textFromHtml(item.content || ""), location = item.location?.name || "";
      if (!isRelevantAngularRole(title, description) || !/\bindia\b|bengaluru|bangalore|hyderabad|pune|chennai|mumbai|gurugram|gurgaon|noida/i.test(location)) return [];
      const [experience_min, experience_max] = extractExperience(description);
      return [{ source: "Company careers", external_id: `${board}:${item.id}`, title, company, location,
        posted_at: item.updated_at?.slice(0, 10) || null, url: item.absolute_url || "", description,
        experience_min, experience_max, scraped_at: scrapedAt }];
    });
  }));
  const jobs = boards.flatMap(result => result.status === "fulfilled" ? result.value : []);
  if (!jobs.length && boards.every(result => result.status === "rejected")) throw new Error("All employer boards failed");
  return jobs;
}

async function fetchLever() {
  const scrapedAt = new Date().toISOString();
  const boards = await Promise.allSettled(Object.entries(LEVER_BOARDS).map(async ([company, board]) => {
    const payload = JSON.parse(await getText(`https://api.lever.co/v0/postings/${board}?mode=json`));
    return payload.map(item => {
      const description = [item.descriptionPlain, ...(item.lists || []).map(entry => entry.content), item.additionalPlain].filter(Boolean).join(" ");
      return normalizePublicJob({ source: "Lever", externalId: item.id, title: item.text, company,
        location: item.categories?.location || "", postedAt: item.createdAt ? new Date(item.createdAt).toISOString() : null,
        url: item.applyUrl || item.hostedUrl, description, scrapedAt });
    }).filter(Boolean);
  }));
  const jobs = boards.flatMap(result => result.status === "fulfilled" ? result.value : []);
  if (boards.every(result => result.status === "rejected")) throw new Error("All seeded Lever boards failed");
  return jobs;
}

async function fetchAshby() {
  const scrapedAt = new Date().toISOString();
  const boards = await Promise.allSettled(Object.entries(ASHBY_BOARDS).map(async ([company, board]) => {
    const payload = JSON.parse(await getText(`https://api.ashbyhq.com/posting-api/job-board/${board}?includeCompensation=true`));
    return (payload.jobs || []).map(item => normalizePublicJob({ source: "Ashby", externalId: item.id || item.jobUrl,
      title: item.title, company, location: [item.location, ...(item.secondaryLocations || []).map(value => value.location)].filter(Boolean).join(" · "),
      postedAt: item.publishedAt, url: item.applyUrl || item.jobUrl, description: item.descriptionHtml || "", scrapedAt })).filter(Boolean);
  }));
  const jobs = boards.flatMap(result => result.status === "fulfilled" ? result.value : []);
  if (boards.every(result => result.status === "rejected")) throw new Error("All seeded Ashby boards failed");
  return jobs;
}

function jsonLdDocuments(html) {
  const documents = [];
  for (const match of html.matchAll(/<script\b[^>]*type=["']application\/ld\+json["'][^>]*>([\s\S]*?)<\/script>/gi)) {
    try {
      const parsed = JSON.parse(match[1]);
      if (Array.isArray(parsed)) documents.push(...parsed);
      else if (Array.isArray(parsed?.["@graph"])) documents.push(...parsed["@graph"]);
      else documents.push(parsed);
    } catch {}
  }
  return documents;
}

export function extractJsonLdJobs(html, pageUrl, scrapedAt = new Date().toISOString()) {
  return jsonLdDocuments(html).flatMap(item => {
    const itemTypes = Array.isArray(item?.["@type"]) ? item["@type"] : [item?.["@type"]];
    if (!itemTypes.includes("JobPosting")) return [];
    const organization = item.hiringOrganization || {}, rawLocation = item.jobLocation || item.applicantLocationRequirements || {};
    const locationData = Array.isArray(rawLocation) ? rawLocation[0] || {} : rawLocation;
    const address = locationData?.address || {};
    const addressValue = name => typeof address[name] === "object" ? address[name]?.name : address[name];
    const location = [addressValue("addressLocality"), addressValue("addressRegion"), addressValue("addressCountry"),
      item.jobLocationType === "TELECOMMUTE" ? "Remote" : ""].filter(Boolean).join(" ");
    const identifier = typeof item.identifier === "object" ? item.identifier?.value : item.identifier;
    const job = normalizePublicJob({ source: "Company careers", externalId: identifier || item.url || pageUrl,
      title: item.title, company: typeof organization === "object" ? organization.name : organization, location,
      postedAt: item.datePosted, url: item.url || pageUrl, description: item.description || "", scrapedAt });
    return job ? [job] : [];
  });
}

async function fetchSeededCareerPages(seedConfig) {
  const seeds = String(seedConfig || "").split(",").map(value => value.trim()).filter(value => value.startsWith("https://")).slice(0, 20);
  const pages = await Promise.allSettled(seeds.map(async url => extractJsonLdJobs(await getText(url), url)));
  return pages.flatMap(result => result.status === "fulfilled" ? result.value : []);
}

async function fetchRemoteOk() {
  const payload = JSON.parse(await getText("https://remoteok.com/api?tag=angular"));
  const scrapedAt = new Date().toISOString();
  return payload.flatMap(item => {
    if (!item?.id) return [];
    const title = textFromHtml(item.position), description = textFromHtml(item.description);
    if (!isRelevantAngularRole(title, description)) return [];
    const [experience_min, experience_max] = extractExperience(description);
    return [{ source: "Remote OK", external_id: String(item.id), title, company: textFromHtml(item.company),
      location: textFromHtml(item.location) || "Remote worldwide", posted_at: item.date?.slice(0, 10) || null,
      url: item.apply_url || item.url || "", description, experience_min, experience_max, scraped_at: scrapedAt }];
  });
}

async function fetchJobListingsApi(apiKey) {
  if (!apiKey) return [];
  const searches = await Promise.allSettled(SEARCH_QUERIES.map(async title => {
    const query = new URLSearchParams({ title, country: "IN", limit: "100" });
    return JSON.parse(await getText(`https://api.joblistingsapi.com/v1/jobs?${query}`, { "X-API-Key": apiKey, Accept: "application/json" })).jobs || [];
  }));
  const items = searches.flatMap(result => result.status === "fulfilled" ? result.value : []);
  const unique = [...new Map(items.filter(item => item?.id).map(item => [String(item.id), item])).values()];
  const scrapedAt = new Date().toISOString();
  return unique.flatMap(item => {
    if (item.status && item.status !== "active") return [];
    const description = textFromHtml(item.description_html), raw = item.location?.raw;
    if (!isRelevantAngularRole(item.title, description)) return [];
    const [experience_min, experience_max] = extractExperience(description);
    return [{ source: `Direct ATS · ${item.source || "employer"}`, external_id: `jla:${item.id}`, title: item.title || "",
      company: item.company || "", location: raw || (typeof item.location === "string" ? item.location : "India"),
      posted_at: (item.listed_at || item.created_at || "").slice(0, 10) || null, url: item.url || "", description,
      experience_min, experience_max, scraped_at: scrapedAt }];
  });
}

export async function fetchAllSources(apiKey, careerPageSeeds) {
  const sources = [["Direct ATS index", () => fetchJobListingsApi(apiKey)], ["Company careers", fetchGreenhouse],
    ["Lever", fetchLever], ["Ashby", fetchAshby], ["Seeded career pages", () => fetchSeededCareerPages(careerPageSeeds)],
    ["Remote OK", fetchRemoteOk], ["LinkedIn", fetchLinkedIn]];
  const results = await Promise.allSettled(sources.map(([, fn]) => fn()));
  const jobs = results.flatMap(result => result.status === "fulfilled" ? result.value : []);
  const warnings = results.flatMap((result, index) => result.status === "rejected" ? [`${sources[index][0]}: ${result.reason?.message || result.reason}`] : []);
  if (!jobs.length && warnings.length) throw new Error(warnings.join("; "));
  return { jobs: dedupeJobs(jobs), warnings };
}
