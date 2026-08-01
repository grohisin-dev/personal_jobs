import assert from "node:assert/strict";
import test from "node:test";
import { buildGoogleAuthorizationUrl, buildJobsQuery, passwordHash, passwordMatches } from "../src/worker.js";
import { SEARCH_QUERIES, dedupeJobs, extractExperience, extractJsonLdJobs, isIndiaEligible, isRelevantAngularRole, parseLinkedInCards, textFromHtml } from "../src/scrapers.js";

test("password hashes use Cloudflare's supported PBKDF2 format", async () => {
  const salt = Uint8Array.from({ length: 16 }, (_, index) => index);
  const hash = await passwordHash("password123", salt);
  assert.equal(hash, "000102030405060708090a0b0c0d0e0f:43ed94b665686e9ca6f2e13a8dd27bd5a7bc585e2607789f1dc9ab9a416de21a");
  assert.equal(await passwordMatches("password123", hash), true);
  assert.equal(await passwordMatches("wrong", hash), false);
});

test("Google authorization uses code flow, state, PKCE, and minimal identity scopes", () => {
  const url = new URL(buildGoogleAuthorizationUrl("client-id", "https://example.com/api/auth/google/callback", "state-token", "challenge"));
  assert.equal(url.origin, "https://accounts.google.com");
  assert.equal(url.searchParams.get("response_type"), "code");
  assert.equal(url.searchParams.get("state"), "state-token");
  assert.equal(url.searchParams.get("code_challenge"), "challenge");
  assert.equal(url.searchParams.get("code_challenge_method"), "S256");
  assert.equal(url.searchParams.get("scope"), "openid email profile");
});

test("job query preserves experience overlap and unspecified behavior", () => {
  const params = new URLSearchParams({ exp_min: "1", exp_max: "4", include_unspecified: "true", q: "Angular" });
  const query = buildJobsQuery(params, 7);
  assert.match(query.sql, /experience_min IS NULL/);
  assert.deepEqual(query.values, [7, "%Angular%", "%Angular%", "%Angular%", 4, 1]);
});

test("job query supports source groups", () => {
  const crawler = buildJobsQuery(new URLSearchParams({ source: "crawler" }), 7);
  assert.match(crawler.sql, /source IN \('Company careers','Lever','Ashby'\)/);
  assert.deepEqual(crawler.values, [7]);
  const direct = buildJobsQuery(new URLSearchParams({ source: "direct" }), 7);
  assert.match(direct.sql, /source LIKE/);
  assert.deepEqual(direct.values, [7, "Direct ATS · %"]);
});

test("experience and LinkedIn parsing match the Python app", () => {
  assert.deepEqual(extractExperience("Requires 3-5 years of experience"), [3, 5]);
  assert.deepEqual(extractExperience("You have 4+ years of relevant experience"), [4, null]);
  assert.deepEqual(extractExperience("Strong Angular skills"), [null, null]);
  assert.equal(textFromHtml("<p>A&amp;B&nbsp; C</p>"), "A&B C");
  const jobs = parseLinkedInCards(`<li><div class="base-card"><a class="base-card__full-link" href="https://in.linkedin.com/jobs/view/angular-dev-at-acme-12345?x=1"></a><h3 class="base-search-card__title"> Angular Developer </h3><h4 class="base-search-card__subtitle">Acme</h4><span class="job-search-card__location">Pune, India</span><time datetime="2026-07-30"></time></div></li>`);
  assert.deepEqual(jobs[0], { external_id: "12345", title: "Angular Developer", company: "Acme", location: "Pune, India", posted_at: "2026-07-30", url: "https://in.linkedin.com/jobs/view/angular-dev-at-acme-12345" });
});

test("expanded searches retain only genuine Angular engineering roles", () => {
  assert.equal(SEARCH_QUERIES.length, 10);
  assert.ok(SEARCH_QUERIES.includes("Frontend Engineer"));
  assert.ok(SEARCH_QUERIES.includes(".NET Angular"));
  assert.equal(isRelevantAngularRole("Frontend Engineer", "Build applications with Angular and TypeScript"), true);
  assert.equal(isRelevantAngularRole("Senior Angular Developer"), true);
  assert.equal(isRelevantAngularRole("Frontend Engineer", "React experience required"), false);
  assert.equal(isRelevantAngularRole("Product Manager", "Works with the Angular engineering team"), false);
});

test("public JSON-LD jobs are extracted and tracking URL duplicates collapse", () => {
  const html = `<script type="application/ld+json">{"@context":"https://schema.org","@type":"JobPosting","identifier":{"value":"acme-1"},"title":"Frontend Engineer","description":"Build Angular applications for our India engineering team.","datePosted":"2026-07-30","hiringOrganization":{"name":"Acme"},"jobLocation":{"address":{"addressLocality":"Bengaluru","addressCountry":"India"}},"url":"https://careers.example/jobs/1?utm_source=search"}</script>`;
  const jobs = extractJsonLdJobs(html, "https://careers.example/jobs", "2026-07-31T00:00:00Z");
  assert.equal(jobs[0].external_id, "acme-1");
  assert.equal(jobs[0].company, "Acme");
  assert.equal(dedupeJobs([jobs[0], { ...jobs[0], url: "https://careers.example/jobs/1?source=ats" }]).length, 1);
  assert.equal(dedupeJobs([
    { ...jobs[0], url: "https://careers.example/jobs?gh_jid=1" },
    { ...jobs[0], external_id: "acme-2", url: "https://careers.example/jobs?gh_jid=2" }
  ]).length, 2);
});

test("remote jobs must explicitly allow India or its region", () => {
  assert.equal(isIndiaEligible("Bengaluru, India"), true);
  assert.equal(isIndiaEligible("Remote", "This role is open worldwide"), true);
  assert.equal(isIndiaEligible("Remote - US", "Applicants must live in the United States"), false);
});
