import unittest
import os
import logging
from unittest.mock import patch, mock_open, MagicMock
from gedcom.parser import Parser
# from gedcom.element.individual import IndividualElement
# from gedcom.element.family import FamilyElement
from gedcom.element.element import Element # Import Element to use its constructor properly
from family_tree_notifier.gedcom_utils import (
    get_hebrew_day_string,
    fix_gedcom_format,
    get_name_from_individual,
    get_all_individuals_names,
    process_event,
    process_individual_events,
    process_family_events,
    process_gedcom_file
)
from family_tree_notifier.constants import HEBREW_MONTHS_MAP, HEBREW_MONTH_NAMES_FULL, HEBREW_DAY_TO_NUM

class TestGedcomUtils(unittest.TestCase):

    def setUp(self):
        # Suppress logging for cleaner test output, unless debugging
        logging.disable(logging.CRITICAL)

        self.test_ged_path = "test_temp.ged"
        self.fixed_ged_path = "fixed_test_temp.ged"
        self.output_csv_path = "output_test.csv"

    def tearDown(self):
        # Clean up created files
        if os.path.exists(self.test_ged_path):
            os.remove(self.test_ged_path)
        if os.path.exists(self.fixed_ged_path):
            os.remove(self.fixed_ged_path)
        if os.path.exists(self.output_csv_path):
            os.remove(self.output_csv_path)
        
        # Re-enable logging after tests
        logging.disable(logging.NOTSET)

    # Test cases for get_hebrew_day_string
    def test_get_hebrew_day_string_single_digit(self):
        self.assertEqual(get_hebrew_day_string(1), "א")
        self.assertEqual(get_hebrew_day_string(9), "ט")

    def test_get_hebrew_day_string_double_digit(self):
        self.assertEqual(get_hebrew_day_string(10), "י")
        self.assertEqual(get_hebrew_day_string(15), "טו")
        self.assertEqual(get_hebrew_day_string(20), "כ")
        self.assertEqual(get_hebrew_day_string(29), "כט")

    def test_get_hebrew_day_string_max_day(self):
        self.assertEqual(get_hebrew_day_string(30), "ל")

    def test_get_hebrew_day_string_out_of_range(self):
        self.assertEqual(get_hebrew_day_string(0), "0")
        self.assertEqual(get_hebrew_day_string(31), "31")
        self.assertEqual(get_hebrew_day_string(-5), "-5")

    # Test cases for get_name_from_individual
    def test_get_name_from_individual_basic(self):
        mock_name_child = MagicMock()
        mock_name_child.get_tag.return_value = "NAME"
        mock_name_child.get_value.return_value = "John /Doe/"
        
        mock_indi_element = MagicMock()
        mock_indi_element.get_child_elements.return_value = [mock_name_child]
        
        self.assertEqual(get_name_from_individual(mock_indi_element), "John Doe")

    def test_get_name_from_individual_no_name(self):
        mock_birt_child = MagicMock()
        mock_birt_child.get_tag.return_value = "BIRT"
        
        mock_indi_element = MagicMock()
        mock_indi_element.get_child_elements.return_value = [mock_birt_child]
        
        self.assertEqual(get_name_from_individual(mock_indi_element), "Unknown Name")

    def test_get_name_from_individual_empty_name(self):
        mock_name_child = MagicMock()
        mock_name_child.get_tag.return_value = "NAME"
        mock_name_child.get_value.return_value = " / / "
        
        mock_indi_element = MagicMock()
        mock_indi_element.get_child_elements.return_value = [mock_name_child]
        mock_indi_element.get_gender.return_value = "M"
        
        self.assertEqual(get_name_from_individual(mock_indi_element), "")

    def test_get_name_from_individual_married_woman_he(self):
        # Setup mock for a married woman with a maiden name
        mock_name_primary = MagicMock()
        mock_name_primary.get_tag.return_value = "NAME"
        mock_name_primary.get_value.return_value = "Sarah /Hadar/"

        mock_surn_primary = MagicMock()
        mock_surn_primary.get_tag.return_value = "SURN"
        mock_surn_primary.get_value.return_value = "Hadar"
        mock_name_primary.get_child_elements.return_value = [mock_surn_primary]

        mock_name_birth = MagicMock()
        mock_name_birth.get_tag.return_value = "NAME"
        mock_name_birth.get_value.return_value = "Sarah /Imenu/"

        mock_type_birth = MagicMock()
        mock_type_birth.get_tag.return_value = "TYPE"
        mock_type_birth.get_value.return_value = "birth"

        mock_surn_birth = MagicMock()
        mock_surn_birth.get_tag.return_value = "SURN"
        mock_surn_birth.get_value.return_value = "Imenu"

        mock_name_birth.get_child_elements.return_value = [mock_type_birth, mock_surn_birth]

        mock_indi_element = MagicMock()
        mock_indi_element.get_child_elements.return_value = [mock_name_primary, mock_name_birth]
        mock_indi_element.get_gender.return_value = "F"

        self.assertEqual(get_name_from_individual(mock_indi_element, lang="he"), "Sarah Hadar לבית Imenu")

    def test_get_name_from_individual_married_woman_en(self):
        # Similar setup but with lang="en"
        mock_name_primary = MagicMock()
        mock_name_primary.get_tag.return_value = "NAME"
        mock_name_primary.get_value.return_value = "Sarah /Hadar/"

        mock_surn_primary = MagicMock()
        mock_surn_primary.get_tag.return_value = "SURN"
        mock_surn_primary.get_value.return_value = "Hadar"
        mock_name_primary.get_child_elements.return_value = [mock_surn_primary]

        mock_name_birth = MagicMock()
        mock_name_birth.get_tag.return_value = "NAME"
        mock_name_birth.get_value.return_value = "Sarah /Imenu/"

        mock_type_birth = MagicMock()
        mock_type_birth.get_tag.return_value = "TYPE"
        mock_type_birth.get_value.return_value = "birth"

        mock_surn_birth = MagicMock()
        mock_surn_birth.get_tag.return_value = "SURN"
        mock_surn_birth.get_value.return_value = "Imenu"

        mock_name_birth.get_child_elements.return_value = [mock_type_birth, mock_surn_birth]

        mock_indi_element = MagicMock()
        mock_indi_element.get_child_elements.return_value = [mock_name_primary, mock_name_birth]
        mock_indi_element.get_gender.return_value = "F"

        self.assertEqual(get_name_from_individual(mock_indi_element, lang="en"), "Sarah Hadar née Imenu")

    def test_get_name_from_individual_same_surname(self):
        # Setup mock for a woman whose maiden name is the same as her current name
        mock_name_primary = MagicMock()
        mock_name_primary.get_tag.return_value = "NAME"
        mock_name_primary.get_value.return_value = "Sarah /Imenu/"

        mock_surn_primary = MagicMock()
        mock_surn_primary.get_tag.return_value = "SURN"
        mock_surn_primary.get_value.return_value = "Imenu"
        mock_name_primary.get_child_elements.return_value = [mock_surn_primary]

        mock_name_birth = MagicMock()
        mock_name_birth.get_tag.return_value = "NAME"
        mock_name_birth.get_value.return_value = "Sarah /Imenu/"

        mock_type_birth = MagicMock()
        mock_type_birth.get_tag.return_value = "TYPE"
        mock_type_birth.get_value.return_value = "birth"

        mock_surn_birth = MagicMock()
        mock_surn_birth.get_tag.return_value = "SURN"
        mock_surn_birth.get_value.return_value = "Imenu"

        mock_name_birth.get_child_elements.return_value = [mock_type_birth, mock_surn_birth]

        mock_indi_element = MagicMock()
        mock_indi_element.get_child_elements.return_value = [mock_name_primary, mock_name_birth]
        mock_indi_element.get_gender.return_value = "F"

        self.assertEqual(get_name_from_individual(mock_indi_element), "Sarah Imenu")

    def test_get_name_from_individual_birth_name_first(self):
        # Setup mock where birth name is first, then married name
        mock_name_birth = MagicMock()
        mock_name_birth.get_tag.return_value = "NAME"
        mock_name_birth.get_value.return_value = "Haya /Benzamra/"
        mock_type_birth = MagicMock()
        mock_type_birth.get_tag.return_value = "TYPE"
        mock_type_birth.get_value.return_value = "birth"
        mock_surn_birth = MagicMock()
        mock_surn_birth.get_tag.return_value = "SURN"
        mock_surn_birth.get_value.return_value = "Benzamra"
        mock_name_birth.get_child_elements.return_value = [mock_type_birth, mock_surn_birth]

        mock_name_married = MagicMock()
        mock_name_married.get_tag.return_value = "NAME"
        mock_name_married.get_value.return_value = "Haya /Hadar/"
        mock_surn_married = MagicMock()
        mock_surn_married.get_tag.return_value = "SURN"
        mock_surn_married.get_value.return_value = "Hadar"
        mock_name_married.get_child_elements.return_value = [mock_surn_married]

        mock_indi_element = MagicMock()
        mock_indi_element.get_child_elements.return_value = [mock_name_birth, mock_name_married]
        mock_indi_element.get_gender.return_value = "F"

        self.assertEqual(get_name_from_individual(mock_indi_element, lang="he"), "Haya Hadar לבית Benzamra")

    def test_get_all_individuals_names_inference(self):
        # Setup mock for father
        mock_father = MagicMock()
        mock_father.get_tag.return_value = "INDI"
        mock_father.get_pointer.return_value = "@I1@"
        mock_father.get_gender.return_value = "M"
        mock_name_f = MagicMock()
        mock_name_f.get_tag.return_value = "NAME"
        mock_name_f.get_value.return_value = "Emanuel /Benzamra/"
        mock_surn_f = MagicMock()
        mock_surn_f.get_tag.return_value = "SURN"
        mock_surn_f.get_value.return_value = "Benzamra"
        mock_name_f.get_child_elements.return_value = [mock_surn_f]
        mock_father.get_child_elements.return_value = [mock_name_f]

        # Setup mock for daughter
        mock_daughter = MagicMock()
        mock_daughter.get_tag.return_value = "INDI"
        mock_daughter.get_pointer.return_value = "@I2@"
        mock_daughter.get_gender.return_value = "F"
        mock_name_d = MagicMock()
        mock_name_d.get_tag.return_value = "NAME"
        mock_name_d.get_value.return_value = "Haya /Hadar/"
        mock_surn_d = MagicMock()
        mock_surn_d.get_tag.return_value = "SURN"
        mock_surn_d.get_value.return_value = "Hadar"
        mock_name_d.get_child_elements.return_value = [mock_surn_d]
        mock_daughter.get_child_elements.return_value = [mock_name_d]

        # Setup mock for family
        mock_fam = MagicMock()
        mock_fam.get_tag.return_value = "FAM"
        mock_husb = MagicMock()
        mock_husb.get_tag.return_value = "HUSB"
        mock_husb.get_value.return_value = "@I1@"
        mock_chil = MagicMock()
        mock_chil.get_tag.return_value = "CHIL"
        mock_chil.get_value.return_value = "@I2@"
        mock_fam.get_child_elements.return_value = [mock_husb, mock_chil]

        root = [mock_father, mock_daughter, mock_fam]
        names = get_all_individuals_names(root, lang="he")

        # Haya Hadar should have inferred maiden name Benzamra from father
        self.assertEqual(names["@I2@"]["display"], "Haya Hadar לבית Benzamra")
        self.assertEqual(names["@I2@"]["short"], "Haya Hadar")

    def test_get_all_individuals_names_husband_inference(self):
        # Setup mock for husband
        mock_husb = MagicMock()
        mock_husb.get_tag.return_value = "INDI"
        mock_husb.get_pointer.return_value = "@I1@"
        mock_husb.get_gender.return_value = "M"
        mock_name_h = MagicMock()
        mock_name_h.get_tag.return_value = "NAME"
        mock_name_h.get_value.return_value = "Yoram /Levi/"
        mock_surn_h = MagicMock()
        mock_surn_h.get_tag.return_value = "SURN"
        mock_surn_h.get_value.return_value = "Levi"
        mock_name_h.get_child_elements.return_value = [mock_surn_h]
        mock_husb.get_child_elements.return_value = [mock_name_h]

        # Setup mock for wife (no surname in tag)
        mock_wife = MagicMock()
        mock_wife.get_tag.return_value = "INDI"
        mock_wife.get_pointer.return_value = "@I2@"
        mock_wife.get_gender.return_value = "F"
        mock_name_w = MagicMock()
        mock_name_w.get_tag.return_value = "NAME"
        mock_name_w.get_value.return_value = "Agnes Esther Hanna"
        mock_name_w.get_child_elements.return_value = []
        mock_wife.get_child_elements.return_value = [mock_name_w]

        # Setup mock for family
        mock_fam = MagicMock()
        mock_fam.get_tag.return_value = "FAM"
        mock_husb_tag = MagicMock()
        mock_husb_tag.get_tag.return_value = "HUSB"
        mock_husb_tag.get_value.return_value = "@I1@"
        mock_wife_tag = MagicMock()
        mock_wife_tag.get_tag.return_value = "WIFE"
        mock_wife_tag.get_value.return_value = "@I2@"
        mock_fam.get_child_elements.return_value = [mock_husb_tag, mock_wife_tag]

        root = [mock_husb, mock_wife, mock_fam]
        names = get_all_individuals_names(root, lang="he")

        # Agnes should have inferred married name Levi from husband
        self.assertEqual(names["@I2@"]["display"], "Agnes Esther Hanna Levi")


    # Test cases for fix_gedcom_format
    def test_fix_gedcom_format_valid_lines(self):
        gedcom_content = [
            "0 @I1@ INDI",
            "1 NAME John /Doe/",
            "2 GIVN John",
            "1 BIRT",
            "2 DATE 1 JAN 1900"
        ]
        with open(self.test_ged_path, "w", encoding="utf-8") as f:
            f.write("\n".join(gedcom_content))
        
        fix_gedcom_format(self.test_ged_path, self.fixed_ged_path)

        with open(self.fixed_ged_path, "r", encoding="utf-8") as f:
            fixed_content = f.read().strip().split("\n")
        
        expected_content = [
            "0 @I1@ INDI",
            "1 NAME John /Doe/",
            "2 GIVN John",
            "1 BIRT",
            "2 DATE 1 JAN 1900"
        ]
        self.assertEqual(fixed_content, expected_content)

    def test_fix_gedcom_format_invalid_lines(self):
        gedcom_content = [
            "0 @I1@ INDI",
            "This is an invalid line", # Should be logged
            "1 NAME John /Doe/",
            "   2 GIVN John", # extra spaces - will be normalized
            "1 BIRT",
            "2 DATE 1 JAN 1900",
            "  Another invalid line with too many spaces" # Should be logged
        ]
        with open(self.test_ged_path, "w", encoding="utf-8") as f:
            f.write("\n".join(gedcom_content))
        
        # Enable logging temporarily for this test to capture warnings
        logging.disable(logging.NOTSET)
        with self.assertLogs('family_tree_notifier.gedcom_utils', level='WARNING') as cm:
            fix_gedcom_format(self.test_ged_path, self.fixed_ged_path)
            self.assertEqual(len(cm.output), 2) # Expect two warning messages
            self.assertIn("WARNING:family_tree_notifier.gedcom_utils:Dropping non-GEDCOM-compliant line: This is an invalid line", cm.output[0])
            # The line is stripped before logging, so the expected string should reflect that
            self.assertIn("WARNING:family_tree_notifier.gedcom_utils:Dropping non-GEDCOM-compliant line: Another invalid line with too many spaces", cm.output[1])
        logging.disable(logging.CRITICAL) # Re-suppress logging

        with open(self.fixed_ged_path, "r", encoding="utf-8") as f:
            fixed_content = f.read().strip().split("\n")
        
        expected_content = [
            "0 @I1@ INDI",
            "1 NAME John /Doe/",
            "2 GIVN John",
            "1 BIRT",
            "2 DATE 1 JAN 1900"
        ]
        self.assertEqual(fixed_content, expected_content)
    
    def test_fix_gedcom_format_empty_input(self):
        with open(self.test_ged_path, "w", encoding="utf-8") as f:
            f.write("")
        
        fix_gedcom_format(self.test_ged_path, self.fixed_ged_path)
        
        with open(self.fixed_ged_path, "r", encoding="utf-8") as f:
            fixed_content = f.read().strip()
        self.assertEqual(fixed_content, "")

    def test_fix_gedcom_format_normalization(self):
        gedcom_content = [
            "0 @I1@ INDI",
            "1 NAME  John   /Doe/", # Multiple spaces
            "2  GIVN John", # Leading spaces on level, should be normalized
            "1 BIRT",
            "2 DATE 1 JAN 1900"
        ]
        with open(self.test_ged_path, "w", encoding="utf-8") as f:
            f.write("\n".join(gedcom_content))
        
        fix_gedcom_format(self.test_ged_path, self.fixed_ged_path)

        with open(self.fixed_ged_path, "r", encoding="utf-8") as f:
            fixed_content = f.read().strip().split("\n")
        
        expected_content = [
            "0 @I1@ INDI",
            "1 NAME John /Doe/",
            "2 GIVN John",
            "1 BIRT",
            "2 DATE 1 JAN 1900"
        ]
        self.assertEqual(fixed_content, expected_content)
    
    # Test cases for process_event
    @patch('family_tree_notifier.gedcom_utils.logger') # Patch the logger specifically
    def test_process_event_hebrew_date_basic(self, mock_logger):
        mock_date_child = MagicMock()
        mock_date_child.get_tag.return_value = "DATE"
        mock_date_child.get_value.return_value = "@#DHEBREW@ 15 KISLEV 5785"

        mock_event_element = MagicMock()
        mock_event_element.get_child_elements.return_value = [mock_date_child]
        mock_event_element.get_tag.return_value = "BIRT" # For event_type fallback

        dates = []
        name = "Test Person"
        event_type = "Birth"
        
        greg_year = process_event(mock_event_element, name, dates, event_type)
        
        # Expecting the Hebrew year as Gregorian if no explicit Gregorian year is provided
        self.assertEqual(greg_year, 5785)
        self.assertEqual(len(dates), 1)
        self.assertEqual(dates[0][0], 3) # KISLEV is 3rd Hebrew month
        self.assertEqual(dates[0][1], 15)
        self.assertEqual(dates[0][2], "טו כסלו")
        self.assertEqual(dates[0][3], "Test Person - Birth: טו כסלו")

    def test_process_individual_events_tracks_event_and_date_indices(self):
        date_children = []
        for date_value in (
            "@#DHEBREW@ 30 KISLEV 5785",
            "@#DHEBREW@ 30 KISLEV 5785",
            "@#DHEBREW@ 30 KISLEV 5785",
        ):
            date_child = MagicMock()
            date_child.get_tag.return_value = "DATE"
            date_child.get_value.return_value = date_value
            date_children.append(date_child)

        first_death = MagicMock()
        first_death.get_tag.return_value = "DEAT"
        first_death.get_child_elements.return_value = date_children[:2]
        second_death = MagicMock()
        second_death.get_tag.return_value = "DEAT"
        second_death.get_child_elements.return_value = date_children[2:]

        individual = MagicMock()
        individual.get_pointer.return_value = "@I674@"
        individual.get_child_elements.return_value = [first_death, second_death]

        dates = []
        individual_details = {"Test Person": {}}
        process_individual_events(individual, "Test Person", dates, individual_details)

        self.assertEqual(
            [
                (row[7]["event_index"], row[7]["date_index"])
                for row in dates
            ],
            [(1, 1), (1, 2), (2, 1)],
        )
        self.assertEqual(dates[0][7]["raw_date"], "@#DHEBREW@ 30 KISLEV 5785")
    
    @patch('family_tree_notifier.gedcom_utils.logger')
    def test_process_event_hebrew_date_with_gregorian_year(self, mock_logger):
        mock_date_child = MagicMock()
        mock_date_child.get_tag.return_value = "DATE"
        mock_date_child.get_value.return_value = "@#DHEBREW@ 10 TEVET 5785 (12 DEC 2024)"

        mock_event_element = MagicMock()
        mock_event_element.get_child_elements.return_value = [mock_date_child]
        mock_event_element.get_tag.return_value = "DEAT"

        dates = []
        name = "Test Person"
        event_type = "Death"
        
        greg_year = process_event(mock_event_element, name, dates, event_type)
        
        self.assertEqual(greg_year, 2024)
        self.assertEqual(len(dates), 1)
        self.assertEqual(dates[0][0], 4) # TEVET is 4th Hebrew month
        self.assertEqual(dates[0][1], 10)
        self.assertEqual(dates[0][2], "י טבת")
        self.assertEqual(dates[0][3], "Test Person - Death: י טבת")

    @patch('family_tree_notifier.gedcom_utils.logger')
    def test_process_event_hebrew_date_no_day(self, mock_logger):
        mock_date_child = MagicMock()
        mock_date_child.get_tag.return_value = "DATE"
        mock_date_child.get_value.return_value = "@#DHEBREW@ ADAR I 5785"

        mock_event_element = MagicMock()
        mock_event_element.get_child_elements.return_value = [mock_date_child]
        mock_event_element.get_tag.return_value = "BIRT"

        dates = []
        name = "Test Person"
        event_type = "Birth"
        
        greg_year = process_event(mock_event_element, name, dates, event_type)
        
        self.assertEqual(greg_year, 5785) # Expect Hebrew year as Gregorian
        self.assertEqual(len(dates), 1)
        self.assertEqual(dates[0][0], 61) # ADAR I is 61st Hebrew month (internal representation)
        self.assertEqual(dates[0][1], 1) # Defaults to day 1
        self.assertEqual(dates[0][2], "א אדר א")
        self.assertEqual(dates[0][3], "Test Person - Birth: א אדר א")

    @patch('family_tree_notifier.gedcom_utils.logger')
    def test_process_event_gregorian_date_only(self, mock_logger):
        mock_date_child = MagicMock()
        mock_date_child.get_tag.return_value = "DATE"
        mock_date_child.get_value.return_value = "1 JAN 1900"

        mock_event_element = MagicMock()
        mock_event_element.get_child_elements.return_value = [mock_date_child]
        mock_event_element.get_tag.return_value = "BIRT"

        dates = []
        name = "Test Person"
        event_type = "Birth"
        
        greg_year = process_event(mock_event_element, name, dates, event_type)
        
        self.assertEqual(greg_year, 1900)
        self.assertEqual(len(dates), 0) # Should not add Gregorian-only dates to 'dates' list

    @patch('family_tree_notifier.gedcom_utils.logger')
    def test_process_event_empty_date(self, mock_logger):
        mock_date_child = MagicMock()
        mock_date_child.get_tag.return_value = "DATE"
        mock_date_child.get_value.return_value = ""

        mock_event_element = MagicMock()
        mock_event_element.get_child_elements.return_value = [mock_date_child]
        mock_event_element.get_tag.return_value = "BIRT"

        dates = []
        name = "Test Person"
        event_type = "Birth"
        
        greg_year = process_event(mock_event_element, name, dates, event_type)
        
        self.assertEqual(greg_year, None)
        self.assertEqual(len(dates), 0)
    
    @patch('family_tree_notifier.gedcom_utils.logger')
    def test_process_event_no_date_tag(self, mock_logger):
        mock_plac_child = MagicMock()
        mock_plac_child.get_tag.return_value = "PLAC"
        mock_plac_child.get_value.return_value = "London"

        mock_event_element = MagicMock()
        mock_event_element.get_child_elements.return_value = [mock_plac_child]
        mock_event_element.get_tag.return_value = "BIRT"

        dates = []
        name = "Test Person"
        event_type = "Birth"
        
        greg_year = process_event(mock_event_element, name, dates, event_type)
        
        self.assertEqual(greg_year, None)
        self.assertEqual(len(dates), 0)

    @patch('family_tree_notifier.gedcom_utils.logger')
    def test_process_event_hebrew_date_with_qualifier(self, mock_logger):
        mock_date_child = MagicMock()
        mock_date_child.get_tag.return_value = "DATE"
        mock_date_child.get_value.return_value = "@#DHEBREW@ ABT 10 SIVAN 5780"

        mock_event_element = MagicMock()
        mock_event_element.get_child_elements.return_value = [mock_date_child]
        mock_event_element.get_tag.return_value = "BIRT"

        dates = []
        name = "Test Person"
        event_type = "Birth"

        greg_year = process_event(mock_event_element, name, dates, event_type)

        self.assertEqual(greg_year, 5780)
        self.assertEqual(len(dates), 1)
        self.assertEqual(dates[0][0], 9)  # SIVAN is 9th Hebrew month
        self.assertEqual(dates[0][1], 10)
        self.assertEqual(dates[0][2], "י סיון")
        self.assertEqual(dates[0][3], "Test Person - Birth: י סיון")
    
    @patch('family_tree_notifier.gedcom_utils.logger')
    def test_process_event_hebrew_date_with_and_qualifier(self, mock_logger):
        mock_date_child = MagicMock()
        mock_date_child.get_tag.return_value = "DATE"
        mock_date_child.get_value.return_value = "@#DHEBREW@ 10 SIVAN AND 11 TAMMUZ 5780"

        mock_event_element = MagicMock()
        mock_event_element.get_child_elements.return_value = [mock_date_child]
        mock_event_element.get_tag.return_value = "BIRT"

        dates = []
        name = "Test Person"
        event_type = "Birth"

        greg_year = process_event(mock_event_element, name, dates, event_type)

        self.assertEqual(greg_year, 5780)
        self.assertEqual(len(dates), 1) # Should only process the first part
        self.assertEqual(dates[0][0], 9)  # SIVAN is 9th Hebrew month
        self.assertEqual(dates[0][1], 10)
        self.assertEqual(dates[0][2], "י סיון")
        self.assertEqual(dates[0][3], "Test Person - Birth: י סיון")


if __name__ == '__main__':
    unittest.main()