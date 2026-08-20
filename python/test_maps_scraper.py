import csv
import io
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(__file__))

import maps_scraper as scraper


EXPECTED_CSV_COLUMNS = (
    "position",
    "title",
    "type",
    "rating",
    "reviews",
    "price",
    "phone",
    "hours",
    "address",
    "extensions",
    "phone_note",
)


class NormalizePlaceTests(unittest.TestCase):
    def test_normalize_place_trims_and_keeps_phone_values(self):
        record = scraper.normalize_place(
            {
                "title": " Example Plumbing ",
                "phone": " (512) 555-0100 ",
                "extensions": [" Onsite services "],
            }
        )

        self.assertEqual(record["title"], "Example Plumbing")
        self.assertEqual(record["phone"], "(512) 555-0100")
        self.assertIsNone(record["phone_note"])
        self.assertEqual(record["extensions"], ["Onsite services"])

    def test_normalize_place_keeps_seven_digit_local_phone(self):
        record = scraper.normalize_place({"phone": " 555-0123 "})

        self.assertEqual(record["phone"], "555-0123")
        self.assertIsNone(record["phone_note"])

    def test_normalize_place_keeps_non_us_phone_formats(self):
        for value in ("+33 1 42 68 53", "+49 (30) 1234/56"):
            with self.subTest(value=value):
                record = scraper.normalize_place({"phone": f" {value} "})

                self.assertEqual(record["phone"], value)
                self.assertIsNone(record["phone_note"])

    def test_normalize_place_keeps_phones_written_with_unicode_decimal_digits(self):
        record = scraper.normalize_place({"phone": " +٩٧١ 2 123 4567 "})

        self.assertEqual(record["phone"], "+٩٧١ 2 123 4567")
        self.assertIsNone(record["phone_note"])

    def test_normalize_place_routes_labels_and_hours_to_phone_note(self):
        for value in ("Online estimates", "Open 24 hours", "Closes 6 PM"):
            with self.subTest(value=value):
                record = scraper.normalize_place({"phone": f"  {value}  "})

                self.assertIsNone(record["phone"])
                self.assertEqual(record["phone_note"], value)


class ScrapeDedupTests(unittest.TestCase):
    @patch.dict(os.environ, {"SCRAPELESS_API_KEY": "test-key"}, clear=False)
    @patch("maps_scraper.fetch_page")
    def test_scrape_dedups_by_trimmed_title_and_contact_value(self, fetch_page):
        fetch_page.side_effect = [
            [
                {"title": " Example Plumbing ", "phone": "  Online estimates  "},
                {"title": "Example Plumbing", "phone": "Online estimates"},
            ],
            [
                {"title": "Example Plumbing", "phone": " (512) 555-0100 "},
                {"title": " Example Plumbing ", "phone": "(512) 555-0100"},
            ],
        ]

        rows = list(scraper.scrape("plumbers in austin", pages=2))

        self.assertEqual(
            [(row["title"], row["phone"], row["phone_note"]) for row in rows],
            [
                ("Example Plumbing", None, "Online estimates"),
                ("Example Plumbing", "(512) 555-0100", None),
            ],
        )


class CsvSchemaTests(unittest.TestCase):
    def test_csv_columns_append_phone_note_at_the_end(self):
        self.assertEqual(scraper.CSV_COLUMNS, EXPECTED_CSV_COLUMNS)

    def test_write_csv_uses_expected_header_and_phone_note_column(self):
        rows = [
            {
                "position": 1,
                "title": "Example Plumbing",
                "type": "Plumber",
                "rating": 4.9,
                "reviews": 120,
                "reviews_original": "(120)",
                "price": "$$",
                "phone": None,
                "phone_note": "Online estimates",
                "hours": "Open now",
                "address": "Austin, TX",
                "extensions": ["Onsite services", "Emergency help"],
            }
        ]

        class NonClosingStringIO(io.StringIO):
            def close(self):
                pass

        handle = NonClosingStringIO()

        with patch("builtins.open", return_value=handle):
            scraper.write_csv(rows, "rows.csv")

        reader = csv.reader(io.StringIO(handle.getvalue()))
        header = next(reader)
        first_row = next(reader)

        self.assertEqual(header, list(EXPECTED_CSV_COLUMNS))
        self.assertEqual(first_row[-1], "Online estimates")
        self.assertEqual(len(first_row), len(EXPECTED_CSV_COLUMNS))


if __name__ == "__main__":
    unittest.main()
