import assert from "node:assert/strict";
import test from "node:test";
import { buildJobsQuery, passwordHash, passwordMatches } from "../src/worker.js";
import { SEARCH_QUERIES, extractExperience, isRelevantAngularRole, parseLinkedInCards, textFromHtml } from "../src/scrapers.js";

test("password hashes use Cloudflare's supported PBKDF2 format", async () => {
  const salt = Uint8Array.from({ length: 16 }, (_, index) => index);
  const hash = await passwordHash("password123", salt);
  assert.equal(hash, "000102030405060708090a0b0c0d0e0f:43ed94b665686e9ca6f2e13a8dd27bd5a7bc585e2607789f1dc9ab9a416de21a");
  assert.equal(await passwordMatches("password123", hash), true);
  assert.equal(await passwordMatches("wrong", hash), false);
});

test("job query preserves experience overlap and unspecified behavior", () => {
  const params = new URLSearchParams({ exp_min: "1", exp_max: "4", include_unspecified: "true", q: "Angular" });
  const query = buildJobsQuery(params, 7);
  assert.match(query.sql, /experience_min IS NULL/);
  assert.deepEqual(query.values, [7, "%Angular%", "%Angular%", "%Angular%", 4, 1]);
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
