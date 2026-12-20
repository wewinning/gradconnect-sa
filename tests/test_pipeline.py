import importlib.util
import pathlib
import unittest
from types import SimpleNamespace
from unittest.mock import patch

MODULE = pathlib.Path(__file__).resolve().parents[1] / "src" / "pipeline.py"
spec = importlib.util.spec_from_file_location("gradconnect_pipeline", MODULE)
pipeline = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pipeline)


class PipelineTests(unittest.TestCase):
    def test_canonical_url_removes_tracking_parameters(self):
        url = "https://Example.com/jobs/role/?utm_source=mail&ref=abc&id=4"
        self.assertEqual(
            pipeline.canonical_url(url),
            "https://example.com/jobs/role?id=4",
        )

    def test_supabase_endpoint_normalizes_project_and_rest_urls(self):
        self.assertEqual(
            pipeline.build_supabase_endpoint("https://project.supabase.co"),
            "https://project.supabase.co/rest/v1/opportunities",
        )
        self.assertEqual(
            pipeline.build_supabase_endpoint("https://project.supabase.co/rest/v1/"),
            "https://project.supabase.co/rest/v1/opportunities",
        )

    def test_supabase_endpoint_rejects_unexpected_path(self):
        with self.assertRaises(ValueError):
            pipeline.build_supabase_endpoint("https://project.supabase.co/other/path")

    def test_date_must_be_real_iso_date(self):
        self.assertIsNone(pipeline.closing_date("31/12/2026"))
        self.assertIsNone(pipeline.closing_date("2026-02-30"))
        self.assertEqual(pipeline.closing_date("2026-12-31"), "2026-12-31")

    def test_search_result_becomes_pending_review_with_no_invented_fields(self):
        item = {
            "url": "https://Example.com/jobs/finance-graduate?utm_source=mail",
            "title": "Finance Graduate Programme 2027",
            "description": "A graduate opportunity in South Africa.",
        }
        row = pipeline.candidate_record(item)
        self.assertIsNotNone(row)
        self.assertEqual(row["status"], "pending_review")
        self.assertEqual(row["opportunity_type"], "graduate_programme")
        self.assertIsNone(row["closing_date"])
        self.assertIsNone(row["application_url"])
        self.assertIsNone(row["employer"])
        self.assertEqual(row["source_url"], "https://example.com/jobs/finance-graduate")
        self.assertTrue(row["dedup_key"])

    def test_internship_and_learnership_types(self):
        self.assertEqual(
            pipeline.infer_opportunity_type("Finance internship", ""),
            "internship",
        )
        self.assertEqual(
            pipeline.infer_opportunity_type("IT learnership", ""),
            "learnership",
        )

    def test_expired_language_is_filtered(self):
        self.assertTrue(pipeline.looks_expired(
            "Graduate Internship Programme",
            "Applications closed. The closing date has passed.",
            {},
        ))

    def test_past_closing_date_is_filtered(self):
        self.assertTrue(pipeline.looks_expired(
            "Finance Internship Programme",
            "Applications close on 2 July 2026.",
            {},
        ))

    def test_current_open_listing_is_not_filtered_as_expired(self):
        self.assertFalse(pipeline.looks_expired(
            "Graduate Internship Programme",
            "Applications open now. Closing date: 31 December 2027.",
            {},
        ))

    def test_generic_directory_pages_are_skipped(self):
        self.assertIsNone(pipeline.candidate_record({
            "url": "https://example.com/jobs",
            "title": "Internship Jobs in South Africa",
            "description": "Find all internships.",
        }))

    def test_social_network_sources_are_skipped(self):
        self.assertIsNone(pipeline.candidate_record({
            "url": "https://www.linkedin.com/jobs/view/123",
            "title": "2027 Graduate Internship",
            "description": "A South African graduate internship.",
        }))

    def test_irrelevant_pages_are_skipped(self):
        self.assertIsNone(pipeline.candidate_record({
            "url": "https://example.com/careers",
            "title": "Experienced Accountant",
            "description": "Five years experience required.",
        }))


    def test_graduates24_title_separates_employer_and_role(self):
        title, employer = pipeline.clean_graduates24_title(
            "Financial Sector Conduct Authority (FSCA): Work Integrated Learning Internships 2027"
        )
        self.assertEqual(title, "Work Integrated Learning Internships 2027")
        self.assertEqual(employer, "Financial Sector Conduct Authority (FSCA)")

    def test_graduates24_extraction_removes_ads_and_related_opportunities(self):
        html = """
        <html><body>
          <header>Site navigation</header>
          <main>
            <h1>Financial Sector Conduct Authority (FSCA): Work Integrated Learning Internships 2027</h1>
            <p>Financial Sector Conduct Authority (FSCA)</p>
            <p>Pretoria, South Africa</p>
            <p>Category: Internships</p>
            <p>Closing date: December 25, 2027</p>
            <p>Share on WhatsApp Share on X Copy Link</p>
            <p>Do you have a CV? Create and download a professional looking CV.</p>
            <article class="entry-content">
              <p>The Financial Sector Conduct Authority (FSCA) invites applications from students studying towards qualifications that require practical workplace experience.</p>
              <h2>Minimum Requirements</h2>
              <ul>
                <li>South African citizen.</li>
                <li>Enrolled in a relevant tertiary qualification.</li>
              </ul>
              <h2>How to Apply</h2>
              <p>Click Here to Apply</p>
              <a href="https://www.fsca.co.za/careers/apply">Click Here to Apply</a>
            </article>
            <section class="related-opportunities">
              <h2>Related Opportunities</h2>
              <p>Other graduate programmes and learnerships.</p>
            </section>
            <footer>Footer links</footer>
          </main>
        </body></html>
        """
        record = pipeline.graduates24_detail_record(
            html,
            "https://www.graduates24.com/fsca-wil-internships",
            "internship",
        )
        self.assertIsNotNone(record)
        self.assertEqual(record["title"], "Work Integrated Learning Internships 2027")
        self.assertEqual(record["employer"], "Financial Sector Conduct Authority (FSCA)")
        self.assertEqual(record["location"], "Pretoria, South Africa")
        self.assertEqual(record["closing_date"], "2027-12-25")
        self.assertEqual(record["application_url"], "https://www.fsca.co.za/careers/apply")
        self.assertIn("Minimum Requirements", record["description"])
        self.assertNotIn("Share on WhatsApp", record["description"])
        self.assertNotIn("Create and download a professional", record["description"])
        self.assertNotIn("Related Opportunities", record["description"])


    def test_graduates24_resolves_internal_apply_redirect(self):
        detail = pipeline.BeautifulSoup(
            '<a href="/Apply/15290">Apply Now</a>', "html.parser"
        )
        redirect_page = (
            '<html><body><a href="https://erecruitment.treasury.gov.za/'
            'eRecruitment/#/browseJobs">Browse Jobs</a></body></html>'
        )
        response = SimpleNamespace(
            url="https://www.graduates24.com/Apply/15290",
            text=redirect_page,
        )
        with patch.object(pipeline.requests, "get", return_value=response) as mocked:
            result = pipeline.graduates24_application_url(
                detail, "https://www.graduates24.com/national-treasury-internships-2027"
            )
        self.assertEqual(
            result,
            "https://erecruitment.treasury.gov.za/eRecruitment/#/browseJobs",
        )
        mocked.assert_called_once()


if __name__ == "__main__":
    unittest.main()
