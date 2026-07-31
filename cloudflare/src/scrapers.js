const GREENHOUSE_BOARDS = {
  Postman: "postman", Thoughtworks: "thoughtworks", PhonePe: "phonepe", Groww: "groww",
  Slice: "slice", InMobi: "inmobi", HackerRank: "hackerrank", Elastic: "elastic",
  MongoDB: "mongodb", Rubrik: "rubrik", Stripe: "stripe", Twilio: "twilio",
  Samsara: "samsara", Udemy: "udemy", Cloudflare: "cloudflare", Datadog: "datadog",
  Okta: "okta", Mixpanel: "mixpanel", Amplitude: "amplitude"
};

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
  for (let page = 0; page < 6; page++) {
    const query = new URLSearchParams({ keywords: "Angular Developer", location: "India", geoId: "102713980", f_TPR: "r2592000", start: String(page * 10) });
    const pageJobs = parseLinkedInCards(await getText(`https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?${query}`));
    if (!pageJobs.length) break;
    found.push(...pageJobs);
  }
  const unique = [...new Map(found.map(job => [job.external_id, job])).values()];
  const scrapedAt = new Date().toISOString();
  return Promise.all(unique.map(async job => {
    let description = "";
    try { description = textFromHtml(await getText(`https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/${job.external_id}`)); } catch {}
    const [experience_min, experience_max] = extractExperience(description);
    return { ...job, source: "LinkedIn", description, experience_min, experience_max, scraped_at: scrapedAt };
  }));
}

async function fetchGreenhouse() {
  const scrapedAt = new Date().toISOString();
  const boards = await Promise.allSettled(Object.entries(GREENHOUSE_BOARDS).map(async ([company, board]) => {
    const payload = JSON.parse(await getText(`https://boards-api.greenhouse.io/v1/boards/${board}/jobs?content=true`));
    return (payload.jobs || []).flatMap(item => {
      const title = item.title || "", description = textFromHtml(item.content || ""), location = item.location?.name || "";
      if (!`${title} ${description}`.toLowerCase().includes("angular") || !/\bindia\b|bengaluru|bangalore|hyderabad|pune|chennai|mumbai|gurugram|gurgaon|noida/i.test(location)) return [];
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

async function fetchRemoteOk() {
  const payload = JSON.parse(await getText("https://remoteok.com/api?tag=angular"));
  const scrapedAt = new Date().toISOString();
  return payload.flatMap(item => {
    if (!item?.id) return [];
    const title = textFromHtml(item.position), description = textFromHtml(item.description);
    if (!`${title} ${description}`.toLowerCase().includes("angular") || !/developer|engineer|frontend|front-end|full.?stack/i.test(title)) return [];
    const [experience_min, experience_max] = extractExperience(description);
    return [{ source: "Remote OK", external_id: String(item.id), title, company: textFromHtml(item.company),
      location: textFromHtml(item.location) || "Remote worldwide", posted_at: item.date?.slice(0, 10) || null,
      url: item.apply_url || item.url || "", description, experience_min, experience_max, scraped_at: scrapedAt }];
  });
}

async function fetchJobListingsApi(apiKey) {
  if (!apiKey) return [];
  const query = new URLSearchParams({ title: "Angular", country: "IN", limit: "100" });
  const payload = JSON.parse(await getText(`https://api.joblistingsapi.com/v1/jobs?${query}`, { "X-API-Key": apiKey, Accept: "application/json" }));
  const scrapedAt = new Date().toISOString();
  return (payload.jobs || []).flatMap(item => {
    if (item.status && item.status !== "active") return [];
    const description = textFromHtml(item.description_html), raw = item.location?.raw;
    const [experience_min, experience_max] = extractExperience(description);
    return [{ source: `Direct ATS · ${item.source || "employer"}`, external_id: `jla:${item.id}`, title: item.title || "",
      company: item.company || "", location: raw || (typeof item.location === "string" ? item.location : "India"),
      posted_at: (item.listed_at || item.created_at || "").slice(0, 10) || null, url: item.url || "", description,
      experience_min, experience_max, scraped_at: scrapedAt }];
  });
}

export async function fetchAllSources(apiKey) {
  const sources = [["Direct ATS index", () => fetchJobListingsApi(apiKey)], ["Company careers", fetchGreenhouse], ["Remote OK", fetchRemoteOk], ["LinkedIn", fetchLinkedIn]];
  const results = await Promise.allSettled(sources.map(([, fn]) => fn()));
  const jobs = results.flatMap(result => result.status === "fulfilled" ? result.value : []);
  const warnings = results.flatMap((result, index) => result.status === "rejected" ? [`${sources[index][0]}: ${result.reason?.message || result.reason}`] : []);
  if (!jobs.length && warnings.length) throw new Error(warnings.join("; "));
  return { jobs, warnings };
}
