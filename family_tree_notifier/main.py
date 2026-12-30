#!/usr/bin/env python3
"""
main.py  "".  GEDCOM downloader + Hebrew-date checker + GitHub-issue creator
New features compared to original:
  - builds a family-tree graph (NetworkX)
  - computes distance/path from PERSONID env-var to every person with upcoming
    birthday / yahrtzeit / anniversary
  - if distance > DISTANCE_THRESHOLD the path is printed in the GitHub issue
"""

import os
import re
import logging
import argparse
from datetime import date, timedelta

from .constants import (
    GOOGLE_DRIVE_FILE_ID, INPUT_GEDCOM_FILE, FIXED_GEDCOM_FILE, OUTPUT_CSV_FILE,
    DISTANCE_THRESHOLD, UPCOMING_DAYS
)
from .google_drive_utils import download_gedcom_from_drive
from .gedcom_utils import fix_gedcom_format, process_gedcom_file
from .hebcal_api import get_hebrew_date_range_api, find_relevant_hebrew_dates, get_parasha_for_week
from .google_contacts_utils import get_upcoming_contact_events
from gedcom.parser import Parser
from .gedcom_graph import build_graph, distance_and_path
from .localization import get_translation
from .issue_generator import build_issue_body


def _normalize_person_name(name):
    """Normalize a display name for duplicate detection."""
    if not name:
        return ""
    cleaned = re.sub(r'["\'()\[\]{}]', ' ', str(name))
    cleaned = re.sub(r'\s+', ' ', cleaned).strip().lower()
    return cleaned


def _names_overlap(name_a, name_b):
    """
    Return True if two names likely refer to the same person.

    Prefer exact / near-exact matches. Avoid matching on a single short
    shared token (common first names alone are too noisy).
    """
    a = _normalize_person_name(name_a)
    b = _normalize_person_name(name_b)
    if not a or not b:
        return False
    if a == b:
        return True
    # One name fully contains the other only when both have enough substance
    # (prevents "דוד" matching every "דוד …" and vice versa on first name alone)
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    if shorter in longer and len(shorter.split()) >= 2:
        return True
    tokens_a = set(a.split())
    tokens_b = set(b.split())
    shared = tokens_a & tokens_b
    # Require at least two shared tokens, or one shared token that is long
    # enough to be a distinctive surname-like token
    if len(shared) >= 2:
        return True
    if len(shared) == 1:
        only = next(iter(shared))
        if len(only) >= 4 and only in tokens_a and only in tokens_b:
            # still too weak alone for Hebrew first names; require both sides
            # to be single-token names that equal that token (already handled
            # by a == b). Do not match on one long token alone.
            return False
    return False


def _extract_contact_name_variants(contact_display_name):
    """
    From contact labels like "אבנר בן זמרה (שקד)" return all name parts
    that might identify the person the event is about.
    """
    if not contact_display_name:
        return []
    variants = [contact_display_name]
    match = re.search(r'\(([^)]+)\)\s*$', str(contact_display_name))
    if match:
        subject = match.group(1).strip()
        if subject:
            variants.append(subject)
        base = contact_display_name[: match.start()].strip()
        if base:
            variants.append(base)
    return variants


def _is_contact_event(gedcom_id):
    """Contact events use People API resource names like people/c123."""
    return isinstance(gedcom_id, str) and gedcom_id.startswith("people/")


def dedupe_contact_events_against_tree(events, tree_person_names):
    """
    Remove Google Contacts events only when the same person already has a
    tree event on the same day with the same event type.

    Presence of the name somewhere in the GEDCOM tree is NOT enough to drop
    a contact event — the tree must actually contribute a matching upcoming
    event. This keeps phone-book-only dates and contact-sourced phone links.
    """
    tree_events = [e for e in events if not _is_contact_event(e[4])]
    contact_events = [e for e in events if _is_contact_event(e[4])]

    kept_contacts = []
    for contact in contact_events:
        c_date, _, c_name, c_type = contact[:4]
        name_variants = _extract_contact_name_variants(c_name)
        skip = False

        # Only skip when an actual tree event matches day + type + name
        for tree in tree_events:
            t_date, _, t_name, t_type = tree[:4]
            if t_date == c_date and t_type == c_type:
                for variant in name_variants:
                    if _names_overlap(t_name, variant):
                        skip = True
                        logging.info(
                            f"Skipping contact event already in tree events: "
                            f"{c_name} ({c_type}) on {c_date} "
                            f"(matched tree name '{t_name}')"
                        )
                        break
            if skip:
                break

        if not skip:
            kept_contacts.append(contact)

    return tree_events + kept_contacts


# ------------------------------------------------------------------ main
def main():
    """
    Main function to orchestrate the entire family tree event notification process.
    """
    parser = argparse.ArgumentParser(description="Generate GitHub issues for upcoming Hebrew calendar events.")
    parser.add_argument("--lang", default="he", choices=["he", "en"], help="Language for the issue (he for Hebrew, en for English).")
    parser.add_argument("--days", type=int, default=UPCOMING_DAYS, help="Number of days to look ahead for events.")
    parser.add_argument("--event-type", default=None, choices=["BIRT", "DEAT", "MARR"], help="Filter events by type (e.g. BIRT for birthdays, DEAT for yahrzeits, MARR for anniversaries).")
    parser.add_argument("--sync-contacts", dest="sync_contacts", action="store_true", default=True, help="Sync upcoming events from Google Contacts notes (enabled by default).")
    parser.add_argument("--no-sync-contacts", dest="sync_contacts", action="store_false", help="Disable Google Contacts sync.")
    args = parser.parse_args()
    lang = args.lang
    num_days = args.days
    event_type_filter = args.event_type
    sync_contacts = args.sync_contacts

    logging.basicConfig(
        level=logging.DEBUG,
        format='%(asctime)s - %(levelname)s - %(message)s',
        handlers=[logging.FileHandler("app.log"), logging.StreamHandler()]
    )
    logging.getLogger().setLevel(logging.INFO)

    logging.info("Step 1: Downloading GEDCOM from Google Drive …")
    if not download_gedcom_from_drive(GOOGLE_DRIVE_FILE_ID, INPUT_GEDCOM_FILE):
        logging.error("Failed to download GEDCOM. Exiting.")
        return

    logging.info("Step 2: Fixing GEDCOM format …")
    fix_gedcom_format(INPUT_GEDCOM_FILE, FIXED_GEDCOM_FILE)

    logging.debug(f"Content of {FIXED_GEDCOM_FILE}:")
    with open(FIXED_GEDCOM_FILE, 'r', encoding='utf-8') as f:
        logging.debug(f.read())

    logging.info("Step 3: Processing GEDCOM …")
    person_id = os.environ.get('PERSONID')
    processed_rows, individual_details, family_details = process_gedcom_file(FIXED_GEDCOM_FILE, OUTPUT_CSV_FILE, lang=lang)
    logging.debug(f"Processed rows from GEDCOM: {processed_rows}")

    if not processed_rows:
        logging.info("No events found in GEDCOM.")
        return

    # Build graph early so all tree display names are available for contact dedupe
    gedcom_parser = Parser()
    gedcom_parser.parse_file(FIXED_GEDCOM_FILE)
    G, id2name = build_graph(FIXED_GEDCOM_FILE, lang=lang)

    # individual_details is now keyed by GEDCOM ID; extract display names for dedupe
    tree_person_names = set()
    for details in individual_details.values():
        if isinstance(details, dict) and details.get("name"):
            tree_person_names.add(details["name"])
    tree_person_names.update(id2name.values())
    for row in processed_rows:
        if isinstance(row, dict):
            name = row.get("name") or row.get("Name")
            if name:
                tree_person_names.add(name)
        elif isinstance(row, (list, tuple)):
            for cell in row:
                if isinstance(cell, str) and len(cell) > 1 and not cell.startswith("@") and not cell.startswith("people/"):
                    # skip pure dates / codes
                    if any(c.isalpha() or '\u0590' <= c <= '\u05FF' for c in cell):
                        tree_person_names.add(cell)

    today_gregorian = date.today()
    hebrew_dates_map = get_hebrew_date_range_api(today_gregorian, num_days)

    relevant_upcoming_dates = find_relevant_hebrew_dates(processed_rows, hebrew_dates_map, has_id_column=True)

    if sync_contacts:
        logging.info("Syncing events from Google Contacts …")
        contact_events = get_upcoming_contact_events(hebrew_dates_map)
        logging.info(f"Found {len(contact_events)} relevant events from Google Contacts.")
        relevant_upcoming_dates.extend(contact_events)
        before = len(relevant_upcoming_dates)
        relevant_upcoming_dates = dedupe_contact_events_against_tree(
            relevant_upcoming_dates, tree_person_names
        )
        skipped = before - len(relevant_upcoming_dates)
        if skipped:
            logging.info(f"Removed {skipped} contact event(s) already present in the family tree.")

    if event_type_filter:
        logging.info(f"Filtering upcoming dates to include only event type: {event_type_filter}")
        relevant_upcoming_dates = [item for item in relevant_upcoming_dates if item[3] == event_type_filter]

    # Chronological order: same day together, tree events before contacts
    relevant_upcoming_dates.sort(key=lambda t: (t[0], 0 if not _is_contact_event(t[4]) else 1, t[2]))

    PERSONID = os.getenv("PERSONID")
    try:
        distance_threshold = int(os.getenv("DISTANCE_THRESHOLD", DISTANCE_THRESHOLD))
    except (ValueError, TypeError):
        distance_threshold = DISTANCE_THRESHOLD

    enriched = []
    for item in relevant_upcoming_dates:
        phone = ""
        origin_hebrew_year = None
        if len(item) >= 7:
            gregorian_date, original_date_str_parsed, name, event_type, gedcom_id, phone, origin_hebrew_year = item[:7]
        elif len(item) >= 6:
            gregorian_date, original_date_str_parsed, name, event_type, gedcom_id, phone = item[:6]
        else:
            gregorian_date, original_date_str_parsed, name, event_type, gedcom_id = item[:5]

        dist = 999
        path = []

        if PERSONID and gedcom_id:
            if "," in gedcom_id:
                husband_id, wife_id = gedcom_id.split(',')

                dist1, path1 = distance_and_path(G, PERSONID, husband_id)
                dist2, path2 = distance_and_path(G, PERSONID, wife_id)

                if dist1 is not None and (dist2 is None or dist1 <= dist2):
                    dist, path = dist1, path1
                elif dist2 is not None:
                    dist, path = dist2, path2

            elif not _is_contact_event(gedcom_id):
                dist_single, path_single = distance_and_path(G, PERSONID, gedcom_id)
                if dist_single is not None:
                    dist, path = dist_single, path_single

        enriched.append((dist, path, gregorian_date, original_date_str_parsed, name, event_type, gedcom_id, phone, origin_hebrew_year))

    parasha = get_parasha_for_week(today_gregorian, lang, num_days)
    if event_type_filter == "DEAT":
        issue_title_base = get_translation(lang, "issue_title_yahrzeits")
    else:
        issue_title_base = get_translation(lang, "issue_title")

    issue_title = f"{issue_title_base} {parasha}" if parasha else f"{issue_title_base}: {today_gregorian.strftime('%Y-%m-%d')}"
    issue_body = build_issue_body(enriched, id2name, today_gregorian, distance_threshold, person_id, gedcom_parser, individual_details, family_details, lang)

    github_output_path = os.getenv("GITHUB_OUTPUT")
    if github_output_path:
        with open(github_output_path, "a", encoding="utf-8") as fh:
            fh.write(f"issue_title={issue_title}\n")
            fh.write("issue_body<<EOF\n")
            fh.write(issue_body)
            fh.write("\nEOF\n")
            if enriched:
                fh.write("has_relevant_dates=true\n")
            else:
                fh.write("has_relevant_dates=false\n")
    else:
        logging.warning("GITHUB_OUTPUT not set. skipping workflow outputs.")

    logging.info("Script finished.")

if __name__ == "__main__":
    main()
