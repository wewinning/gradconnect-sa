import importlib.util
import pathlib
import unittest

MODULE = pathlib.Path(__file__).resolve().parents[1] / "src" / "pipeline.py"
spec = importlib.util.spec_from_file_location("gradconnect_pipeline", MODULE)
pipeline = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pipeline)


class PipelineTests(unittest.TestCase):
    def test_canonical_url_removes_tracking(self):
        url = "https://Example.com/jobs/role/?utm_source=mail&ref=abc&id=4"
        self.assertEqual(
            pipeline.canonical_url(url),
            "https://example.com/jobs/role?id=4",
        )

    def test_date_must_be_real_iso_date(self):
        self.assertIsNone(pipeline.closing_date("31/12/2026"))
        self.assertIsNone(pipeline.closing_date("2026-02-30"))
        self.assertEqual(pipeline.closing_date("2026-12-31"), "2026-12-31")

    def test_new_record_always_pending_review(self):
        details = {
            "is_opportunity": True,
            "is_south_africa_relevant": True,
            "title": "Finance Graduate Programme",
            "employer": "Example Bank",
            "opportunity_type": "graduate_programme",
            "industry": "Finance",
            "qualification_levels": ["Bachelor degree"],
            "fields_of_study": ["Economics", "Finance"],
            "description": "A graduate programme.",
            "eligibility": None,
            "location": "Johannesburg",
            "closing_date": None,
            "application_url": "https://example.com/apply",
            "evidence_notes": "Listed on source page.",
        }
        row = pipeline.to_record(
            details,
            "https://example.com/jobs/finance?utm_campaign=mail",
            "Careers",
        )
        self.assertEqual(row["status"], "pending_review")
        self.assertEqual(row["source_url"], "https://example.com/jobs/finance")
        self.assertEqual(row["application_url"], "https://example.com/apply")
        self.assertTrue(row["dedup_key"])

    def test_irrelevant_page_is_skipped(self):
        self.assertIsNone(pipeline.to_record(
            {"is_opportunity": False, "is_south_africa_relevant": True},
            "https://example.com/careers",
            "Careers",
        ))


if __name__ == "__main__":
    unittest.main()
