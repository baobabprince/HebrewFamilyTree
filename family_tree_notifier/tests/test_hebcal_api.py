import unittest
from unittest.mock import patch, MagicMock
from datetime import date
from family_tree_notifier.hebcal_api import (
    find_relevant_hebrew_dates,
    get_hebrew_date_from_api,
    get_gregorian_date_from_hebrew_api,
    get_parasha_for_week,
)

class TestHebcalApi(unittest.TestCase):
    @patch('family_tree_notifier.hebcal_api.requests.get')
    def test_get_hebrew_date_from_api_shvat(self, mock_get):
        # Test cases for 5 upcoming dates in Sh'vat 5785 (Jan/Feb 2025)
        test_cases = [
            (date(2025, 1, 30), 5, 1), # 1 Sh'vat 5785
            (date(2025, 1, 31), 5, 2), # 2 Sh'vat 5785
            (date(2025, 2, 1), 5, 3),  # 3 Sh'vat 5785
            (date(2025, 2, 2), 5, 4),  # 4 Sh'vat 5785
            (date(2025, 2, 3), 5, 5)   # 5 Sh'vat 5785
        ]

        for gregorian_date, expected_month, expected_day in test_cases:
            with self.subTest(gregorian_date=gregorian_date):
                # Configure the mock response from Hebcal API
                mock_response = MagicMock()
                mock_response.is_redirect = False
                # Simulate the API returning "Sh'vat"
                mock_response.json.return_value = {"hm": "Sh'vat", "hd": expected_day, "hy": "5785"}
                mock_get.return_value = mock_response

                # Call the function under test
                result = get_hebrew_date_from_api(gregorian_date)

                # Assert the expected outcome
                self.assertEqual(result, (expected_month, expected_day))

    @patch('family_tree_notifier.hebcal_api.requests.get')
    def test_get_parasha_for_week_hebrew(self, mock_get):
        # Configure the mock response from Hebcal API
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "items": [
                {"category": "parashat", "hebrew": "פרשת ויחי"}
            ]
        }
        mock_get.return_value = mock_response

        # Call the function under test
        result = get_parasha_for_week(date(2024, 1, 1), lang="he")

        # Assert the expected outcome
        self.assertEqual(result, "פרשת ויחי")

    @patch('family_tree_notifier.hebcal_api.requests.get')
    def test_get_parasha_for_week_english(self, mock_get):
        # Configure the mock response from Hebcal API
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "items": [
                {"category": "parashat", "title": "Parashat Vayechi"}
            ]
        }
        mock_get.return_value = mock_response

        # Call the function under test
        result = get_parasha_for_week(date(2024, 1, 1), lang="en")

        # Assert the expected outcome
        self.assertEqual(result, "Parashat Vayechi")

    def test_relevant_dates_drop_duplicate_events_for_same_person_and_date(self):
        source_rows = [
            (
                "ל כסלו",
                "Test Person",
                "DEAT",
                "@I674@",
                {
                    "event_tag": "DEAT",
                    "event_index": 1,
                    "date_index": 2,
                    "raw_date": "@#DHEBREW@ 30 KISLEV 5785",
                },
            ),
            (
                "ל כסלו",
                "Test Person",
                "DEAT",
                "@I674@",
                {
                    "event_tag": "DEAT",
                    "event_index": 2,
                    "date_index": 2,
                    "raw_date": "@#DHEBREW@ 30 KISLEV 5785",
                },
            ),
            (
                "ל כסלו",
                "Test Person",
                "BIRT",
                "@I674@",
                {
                    "event_tag": "BIRT",
                    "event_index": 1,
                    "date_index": 2,
                    "raw_date": "@#DHEBREW@ 30 KISLEV 5785",
                },
            ),
            (
                "ל כסלו",
                "Another Person",
                "DEAT",
                "@I675@",
                {
                    "event_tag": "DEAT",
                    "event_index": 1,
                    "date_index": 2,
                    "raw_date": "@#DHEBREW@ 30 KISLEV 5785",
                },
            ),
        ]

        with self.assertLogs(level="INFO") as captured:
            results = find_relevant_hebrew_dates(
                source_rows,
                {(3, 30): date(2026, 12, 10)},
                has_id_column=True,
            )

        self.assertEqual(len(results), 3)
        self.assertEqual([result[3] for result in results], ["DEAT", "BIRT", "DEAT"])
        self.assertIn("@I674@ DEAT #1 DATE #2", captured.output[0])
        self.assertIn("Skipping duplicate relevant date", captured.output[1])
        self.assertIn("@I674@ DEAT #2 DATE #2", captured.output[1])
        self.assertIn("duplicates source=@I674@ DEAT #1 DATE #2", captured.output[1])

    def test_duplicate_suppression_covers_all_gedcom_event_types(self):
        individual_events = ("BIRT", "DEAT")
        family_events = ("MARR", "DIV", "ANUL", "ENGA", "MARB", "MARC", "MARL", "MARS", "EVEN")
        source_rows = []

        for event_type in individual_events + family_events:
            if event_type in individual_events:
                name, gedcom_id = "Test Person", "@I674@"
            else:
                name, gedcom_id = "Test Couple", "@I1@,@I2@"
            source_rows.extend([
                ("ל כסלו", name, event_type, gedcom_id),
                ("ל כסלו", name, event_type, gedcom_id),
            ])

        with self.assertLogs(level="INFO") as captured:
            results = find_relevant_hebrew_dates(
                source_rows,
                {(3, 30): date(2026, 12, 10)},
                has_id_column=True,
            )

        self.assertEqual(len(results), len(individual_events) + len(family_events))
        self.assertEqual(
            {result[3] for result in results},
            set(individual_events + family_events),
        )
        self.assertEqual(
            sum("Skipping duplicate relevant date" in line for line in captured.output),
            len(individual_events) + len(family_events),
        )

if __name__ == '__main__':
    unittest.main()
