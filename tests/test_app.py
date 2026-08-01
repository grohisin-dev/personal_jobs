import tempfile
import unittest
from pathlib import Path

import db
from scrapers import (SEARCH_QUERIES, LinkedInCardsParser, dedupe_jobs,
                      extract_experience, extract_jsonld_jobs,
                      is_india_eligible, is_relevant_angular_role)


class ParserTests(unittest.TestCase):
    def test_parses_public_job_card(self):
        parser = LinkedInCardsParser()
        parser.feed('''<li><div class="base-card base-search-card"><a class="base-card__full-link" href="https://in.linkedin.com/jobs/view/angular-dev-at-acme-12345?x=1"></a><h3 class="base-search-card__title"> Angular Developer </h3><h4 class="base-search-card__subtitle">Acme</h4><span class="job-search-card__location">Pune, India</span><time datetime="2026-07-30"></time></div></li>''')
        self.assertEqual(parser.jobs[0]["external_id"], "12345")
        self.assertEqual(parser.jobs[0]["title"], "Angular Developer")
        self.assertEqual(parser.jobs[0]["posted_at"], "2026-07-30")

    def test_extracts_experience_range(self):
        self.assertEqual(extract_experience("Requires 3-5 years of experience"), (3, 5))
        self.assertEqual(extract_experience("You have 4+ years of relevant experience"), (4, None))
        self.assertEqual(extract_experience("Strong Angular skills"), (None, None))

    def test_expanded_queries_and_relevance_filter(self):
        self.assertEqual(len(SEARCH_QUERIES), 10)
        self.assertIn("Frontend Engineer", SEARCH_QUERIES)
        self.assertIn(".NET Angular", SEARCH_QUERIES)
        self.assertTrue(is_relevant_angular_role("Frontend Engineer", "Build applications with Angular and TypeScript"))
        self.assertTrue(is_relevant_angular_role("Senior Angular Developer"))
        self.assertFalse(is_relevant_angular_role("Frontend Engineer", "React experience required"))
        self.assertFalse(is_relevant_angular_role("Product Manager", "Works with the Angular engineering team"))

    def test_extracts_public_jsonld_job_and_deduplicates_tracking_urls(self):
        html = '''<script type="application/ld+json">{"@context":"https://schema.org","@type":"JobPosting","identifier":{"value":"acme-1"},"title":"Frontend Engineer","description":"Build Angular applications for our India engineering team.","datePosted":"2026-07-30","hiringOrganization":{"name":"Acme"},"jobLocation":{"address":{"addressLocality":"Bengaluru","addressCountry":"India"}},"url":"https://careers.example/jobs/1?utm_source=search"}</script>'''
        jobs = extract_jsonld_jobs(html, "https://careers.example/jobs")
        self.assertEqual(jobs[0]["external_id"], "acme-1")
        self.assertEqual(jobs[0]["company"], "Acme")
        duplicate = dict(jobs[0], url="https://careers.example/jobs/1?source=ats")
        self.assertEqual(len(dedupe_jobs([jobs[0], duplicate])), 1)
        other_job = dict(jobs[0], external_id="acme-2", url="https://careers.example/jobs?gh_jid=2")
        first_job = dict(jobs[0], url="https://careers.example/jobs?gh_jid=1")
        self.assertEqual(len(dedupe_jobs([first_job, other_job])), 2)

    def test_remote_roles_must_explicitly_allow_india_region(self):
        self.assertTrue(is_india_eligible("Bengaluru, India"))
        self.assertTrue(is_india_eligible("Remote", "This role is open worldwide"))
        self.assertFalse(is_india_eligible("Remote - US", "Applicants must live in the United States"))


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.old_path = db.DB_PATH
        self.temp = tempfile.TemporaryDirectory()
        db.DB_PATH = Path(self.temp.name) / "test.db"
        db.init_db()

    def tearDown(self):
        db.DB_PATH = self.old_path
        self.temp.cleanup()

    def test_upsert_and_date_filter(self):
        base = {"source":"Test","company":"Acme","location":"India","url":"https://example.com/1","description":"","scraped_at":"2026-07-31T00:00:00Z"}
        db.upsert_jobs([dict(base, external_id="1", title="Angular Dev", posted_at="2026-07-30"), dict(base, external_id="2", title="Frontend Dev", posted_at="2026-06-01")])
        self.assertEqual(len(db.list_jobs(date_from="2026-07-01")), 1)
        db.upsert_jobs([dict(base, external_id="1", title="Senior Angular Dev", posted_at="2026-07-30")])
        self.assertEqual(len(db.list_jobs()), 2)
        self.assertEqual(db.list_jobs(query="Senior")[0]["title"], "Senior Angular Dev")

    def test_filters_for_candidate_experience(self):
        base = {"source":"Test","company":"Acme","location":"India","url":"https://example.com/1","description":"","scraped_at":"2026-07-31T00:00:00Z","posted_at":"2026-07-30"}
        db.upsert_jobs([dict(base, external_id="1", title="Junior", experience_min=1, experience_max=3), dict(base, external_id="2", title="Senior", experience_min=5, experience_max=None)])
        self.assertEqual(db.list_jobs(experience=2)[0]["title"], "Junior")
        self.assertEqual(db.list_jobs(experience=4), [])
        self.assertEqual(db.list_jobs(experience=6)[0]["title"], "Senior")

    def test_range_includes_unspecified(self):
        base = {"source":"Test","company":"Acme","location":"India","url":"https://example.com/1","description":"","scraped_at":"2026-07-31T00:00:00Z","posted_at":"2026-07-30"}
        db.upsert_jobs([dict(base, external_id="1", title="Junior", experience_min=1, experience_max=3), dict(base, external_id="2", title="Unknown", experience_min=None, experience_max=None), dict(base, external_id="3", title="Lead", experience_min=7, experience_max=None)])
        titles = {job["title"] for job in db.list_jobs(experience_min=1, experience_max=4, include_unspecified=True)}
        self.assertEqual(titles, {"Junior", "Unknown"})

    def test_filters_source_groups_without_removing_other_jobs(self):
        base = {"company":"Acme","location":"India","url":"https://example.com/1","description":"","scraped_at":"2026-07-31T00:00:00Z","posted_at":"2026-07-30"}
        db.upsert_jobs([
            dict(base, source="Lever", external_id="1", title="Crawler role"),
            dict(base, source="LinkedIn", external_id="2", title="LinkedIn role"),
            dict(base, source="Remote OK", external_id="3", title="Remote role"),
        ])
        self.assertEqual(len(db.list_jobs()), 3)
        self.assertEqual(db.list_jobs(source_group="crawler")[0]["title"], "Crawler role")
        self.assertEqual(db.list_jobs(source_group="linkedin")[0]["title"], "LinkedIn role")
        self.assertEqual(db.list_jobs(source_group="remote")[0]["title"], "Remote role")

    def test_account_and_application_tracking(self):
        user = db.create_user("Rohit", "rohit@example.com", "password123")
        self.assertEqual(db.authenticate("ROHIT@example.com", "password123")["id"], user["id"])
        self.assertIsNone(db.authenticate("rohit@example.com", "wrong-password"))
        token = db.create_session(user["id"])
        self.assertEqual(db.user_for_session(token)["email"], "rohit@example.com")
        job = {"source":"Test","external_id":"1","title":"Angular Dev","company":"Acme","location":"India","url":"https://example.com/1","description":"","scraped_at":"2026-07-31T00:00:00Z","posted_at":"2026-07-30"}
        db.upsert_jobs([job])
        job_id = db.list_jobs()[0]["id"]
        db.track_application(user["id"], job_id, "opened")
        db.track_application(user["id"], job_id, "applied")
        db.track_application(user["id"], job_id, "opened")
        self.assertEqual(db.application_summary(user["id"])["counts"]["applied"], 1)


if __name__ == "__main__":
    unittest.main()
