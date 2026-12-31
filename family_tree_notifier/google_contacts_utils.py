import re
import os
import json
import logging
from datetime import date
from google.oauth2.credentials import Credentials
from google.oauth2 import service_account
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from .constants import HEBREW_MONTHS_MAP, HEBREW_MONTH_NAMES_FULL, HEBREW_DAY_TO_NUM
from .gedcom_utils import get_hebrew_day_string
from .phone_utils import primary_phone

SCOPES = [
    'https://www.googleapis.com/auth/drive.readonly',
    'https://www.googleapis.com/auth/contacts.readonly'
]

logger = logging.getLogger(__name__)

GREGORIAN_MONTHS = {
    'january': 1, 'jan': 1, 'ינואר': 1, 'ינו׳': 1,
    'february': 2, 'feb': 2, 'פברואר': 2, 'פבר׳': 2,
    'march': 3, 'mar': 3, 'מרץ': 3, 'מרס': 3,
    'april': 4, 'apr': 4, 'אפריל': 4, 'אפר׳': 4,
    'may': 5, 'מאי': 5,
    'june': 6, 'jun': 6, 'יוני': 6,
    'july': 7, 'jul': 7, 'יולי': 7,
    'august': 8, 'aug': 8, 'אוגוסט': 8, 'אוג׳': 8,
    'september': 9, 'sep': 9, 'sept': 9, 'ספטמבר': 9, 'ספט׳': 9,
    'october': 10, 'oct': 10, 'אוקטובר': 10, 'אוק׳': 10,
    'november': 11, 'nov': 11, 'נובמבר': 11, 'נוב׳': 11,
    'december': 12, 'dec': 12, 'דצמבר': 12, 'דצמ׳': 12,
}

_RELATIONSHIP_PREFIXES = (
    'אשתו', 'בעלה', 'בעל', 'אשת', 'בנו', 'בתו', 'בן', 'בת',
    'אביו', 'אמו', 'אבא', 'אמא', 'אחיו', 'אחותו', 'אח', 'אחות',
    'חתנו', 'כלתו', 'סבו', 'סבתו', 'נכדו', 'נכדתו',
    'wife', 'husband', 'son', 'daughter', 'father', 'mother',
    'brother', 'sister', 'spouse',
)


# Gematria values for Hebrew year letters (without thousands marker)
_GEMATRIA = {
    'א': 1, 'ב': 2, 'ג': 3, 'ד': 4, 'ה': 5, 'ו': 6, 'ז': 7, 'ח': 8, 'ט': 9,
    'י': 10, 'כ': 20, 'ך': 20, 'ל': 30, 'מ': 40, 'ם': 40, 'נ': 50, 'ן': 50,
    'ס': 60, 'ע': 70, 'פ': 80, 'ף': 80, 'צ': 90, 'ץ': 90, 'ק': 100, 'ר': 200,
    'ש': 300, 'ת': 400,
}


def _normalize_hebrew_year_token(token):
    """Strip quotes/gershayim/geresh so תשע\"ט / תשע״ט / תשע''ט → תשעט."""
    if not token:
        return ""
    # Common quote-like marks used inside Hebrew years
    for ch in (
        '"', "'", '׳', '״', '″', '“', '”', '„', '‟',
        '`', '´', '′', '‛',
    ):
        token = token.replace(ch, '')
    return token.strip()


def _is_hebrew_month_token(token):
    """True if token is a known month name (optional leading ב)."""
    if not token:
        return False
    clean = _normalize_hebrew_year_token(token)
    candidates = [clean, clean.upper()]
    if clean.startswith('ב') and len(clean) > 2:
        rest = clean[1:]
        candidates.extend([rest, rest.upper()])
    for candidate in candidates:
        if candidate in HEBREW_MONTHS_MAP or candidate.upper() in HEBREW_MONTHS_MAP:
            return True
    return False


def _parse_hebrew_year_token(token):
    """
    Parse a Hebrew year token into an integer (e.g. 5779).

    Accepts digits (5779, 779) and gematria (תשעט, תשע"ט, התשעט).
    Month names must not be treated as years.
    """
    if not token:
        return None
    raw = _normalize_hebrew_year_token(token)
    if not raw:
        return None
    if _is_hebrew_month_token(token) or _is_hebrew_month_token(raw):
        return None
    # Numeric 3–4 digit year
    if raw.isdigit() and 3 <= len(raw) <= 4:
        year = int(raw)
        if year < 1000:
            year += 5000
        return year
    # Strip leading ה (התשעט / ה'תשע\"ט after quote removal)
    if raw.startswith('ה') and len(raw) > 1 and raw[1] in _GEMATRIA:
        raw = raw[1:]
    # Practical years 5700–5999 always include ת (400).
    if 'ת' not in raw:
        return None
    total = 0
    for ch in raw:
        if ch not in _GEMATRIA:
            return None
        total += _GEMATRIA[ch]
    if total <= 0 or total > 999:
        return None
    return 5000 + total


def _extract_trailing_hebrew_year(words):
    """
    If the last token(s) look like a Hebrew year, return (year, words_without_year).
    Otherwise (None, words).
    """
    if not words:
        return None, words
    year = _parse_hebrew_year_token(words[-1])
    if year is not None:
        return year, words[:-1]
    return None, words


def get_people_service():
    creds = None
    if os.path.exists('token.json'):
        try:
            creds = Credentials.from_authorized_user_file('token.json', SCOPES)
        except Exception as e:
            logger.warning(f"Failed to load token.json: {e}")

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as e:
                logger.warning(f"Failed to refresh credentials: {e}")
                creds = None

        if not creds:
            credentials_json = os.environ.get('GOOGLE_APPLICATION_CREDENTIALS') or os.environ.get('GOOGLE_CREDENTIALS_JSON')
            if credentials_json:
                try:
                    if os.path.exists(credentials_json):
                        creds = service_account.Credentials.from_service_account_file(credentials_json, scopes=SCOPES)
                    else:
                        credentials_info = json.loads(credentials_json)
                        creds = service_account.Credentials.from_service_account_info(credentials_info, scopes=SCOPES)
                except Exception as e:
                    logger.error(f"Error loading credentials for People API: {e}")
                    return None
            else:
                logger.info("No credentials provided for Google People API.")
                return None

    try:
        return build('people', 'v1', credentials=creds)
    except Exception as e:
        logger.error(f"Error building People API service: {e}")
        return None


def _strip_optional_hebrew_year(words):
    if not words:
        return words
    # Reuse year parser: if last token is a year, drop it
    if _parse_hebrew_year_token(words[-1]) is not None:
        return words[:-1]
    return words


def _is_relationship_label(text):
    if not text:
        return False
    cleaned = text.strip()
    for sep in (':', '–', '-', ' '):
        if sep in cleaned:
            head = cleaned.split(sep, 1)[0].strip()
            if head in _RELATIONSHIP_PREFIXES:
                return True
    return cleaned in _RELATIONSHIP_PREFIXES


def _parse_month_day_only(text):
    words = _strip_optional_hebrew_year(text.split())
    for i, w in enumerate(words):
        clean = w.replace('"', '').replace("'", "").replace('׳', '')
        cand = clean[1:] if clean.startswith('ב') and len(clean) > 2 else clean
        if cand.upper() in HEBREW_MONTHS_MAP or clean in HEBREW_MONTHS_MAP:
            return True
        if i + 1 < len(words):
            two = f"{words[i]} {words[i+1]}".replace('"', '').replace("'", "").replace('׳', '')
            if two.upper() in HEBREW_MONTHS_MAP or two in HEBREW_MONTHS_MAP:
                return True
    return False


def _parse_single_line_for_date(line_clean):
    if not line_clean:
        return None

    line_lower = line_clean.lower()
    if any(kw in line_lower or kw in line_clean for kw in ["יארצייט", "פטירה", "נפטר", "נפטרה", "yahrzeit", "death", "died"]):
        event_type = "DEAT"
    elif any(kw in line_lower or kw in line_clean for kw in ["נישואין", "חתונה", "anniversary", "wedding", "marriage"]):
        event_type = "MARR"
    else:
        event_type = "BIRT"

    subject_name = None
    date_part = line_clean

    for sep in [' - ', ' – ', ' : ', ':', '-']:
        if sep in line_clean:
            parts = line_clean.split(sep, 1)
            left, right = parts[0].strip(), parts[1].strip()
            if left and not _parse_month_day_only(left):
                date_part = right
                subject_name = left
                break

    raw_words = date_part.split()
    hebrew_year, words_no_year = _extract_trailing_hebrew_year(raw_words)
    words = _strip_optional_hebrew_year(words_no_year)
    month_num = None
    month_idx = -1

    for i in range(len(words) - 1):
        candidate_raw = f"{words[i]} {words[i+1]}".replace('"', '').replace("'", "").replace('׳', '')
        if candidate_raw.upper() in HEBREW_MONTHS_MAP:
            month_num = HEBREW_MONTHS_MAP[candidate_raw.upper()]
            month_idx = i
            break
        if candidate_raw in HEBREW_MONTHS_MAP:
            month_num = HEBREW_MONTHS_MAP[candidate_raw]
            month_idx = i
            break

    if month_num is None:
        for i in range(len(words)):
            clean_word = words[i].replace('"', '').replace("'", "").replace('׳', '')
            candidate_clean = clean_word[1:] if clean_word.startswith("ב") and len(clean_word) > 2 else clean_word
            if candidate_clean.upper() in HEBREW_MONTHS_MAP:
                month_num = HEBREW_MONTHS_MAP[candidate_clean.upper()]
                month_idx = i
                break
            if clean_word in HEBREW_MONTHS_MAP:
                month_num = HEBREW_MONTHS_MAP[clean_word]
                month_idx = i
                break

    if month_num is None:
        return None

    day = 1
    day_idx = month_idx - 1
    if month_idx > 0:
        day_candidate_str = words[month_idx - 1].replace('"', '').replace("'", "").replace('׳', '').replace(',', '').strip()
        if day_candidate_str in HEBREW_DAY_TO_NUM:
            day = HEBREW_DAY_TO_NUM[day_candidate_str]
        else:
            try:
                day = int(day_candidate_str)
            except ValueError:
                day_idx = -1

    # Same-line subject only (words before the day token), e.g. "נטע א ניסן".
    # Do NOT pull names from adjacent lines — that invented dates for people
    # who only appeared as a bare name in the note (e.g. אלישבע).
    if not subject_name and day_idx > 0:
        name_words = words[:day_idx]
        while name_words and name_words[0] in _RELATIONSHIP_PREFIXES:
            name_words = name_words[1:]
        if name_words:
            subject_name = ' '.join(name_words).strip() or None

    hebrew_month_name = HEBREW_MONTH_NAMES_FULL.get(month_num, "")
    formatted_hebrew_date = f"{get_hebrew_day_string(day)} {hebrew_month_name}"
    return (month_num, day, formatted_hebrew_date, event_type, subject_name, hebrew_year)


def _parse_gregorian_partial_date(line_clean):
    if not line_clean:
        return None
    line_lower = line_clean.lower()
    if any(kw in line_lower or kw in line_clean for kw in ["יארצייט", "פטירה", "נפטר", "נפטרה", "yahrzeit", "death", "died"]):
        event_type = "DEAT"
    elif any(kw in line_lower or kw in line_clean for kw in ["נישואין", "חתונה", "anniversary", "wedding", "marriage"]):
        event_type = "MARR"
    else:
        event_type = "BIRT"

    subject_name = None
    date_part = line_clean
    for sep in [' - ', ' – ', ' : ', ':', '-']:
        if sep in line_clean:
            left, right = line_clean.split(sep, 1)
            if any(c.isalpha() or '\u0590' <= c <= '\u05FF' for c in left):
                subject_name = left.strip()
                date_part = right.strip()
                break

    m = re.search(r'\b(\d{1,2})[./-](\d{1,2})(?:[./-](\d{2,4}))?\b', date_part)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        if a > 12 and b <= 12:
            day, month = a, b
        elif b > 12 and a <= 12:
            month, day = a, b
        else:
            day, month = a, b
        if 1 <= month <= 12 and 1 <= day <= 31:
            return (month, day, event_type, subject_name)

    tokens = re.findall(r'[\w\u0590-\u05FF]+', date_part, flags=re.UNICODE)
    month = day = None
    for i, tok in enumerate(tokens):
        if tok.lower() in GREGORIAN_MONTHS:
            month = GREGORIAN_MONTHS[tok.lower()]
            for j in (i - 1, i + 1):
                if 0 <= j < len(tokens) and tokens[j].isdigit():
                    day = int(tokens[j])
                    break
            break
    if month and day and 1 <= day <= 31:
        return (month, day, event_type, subject_name)
    return None


def parse_hebrew_date_and_event_type_from_note(note_text):
    """
    Parse Hebrew dates from a contact note.

    Only same-line subjects are accepted:
      - "נטע - א ניסן"
      - "נטע א ניסן"
      - "א ניסן"  (no subject → attributed to the contact later)

    Bare names on neighboring lines are ignored so people without a date
    never inherit someone else's (or the contact's) date.
    """
    if not note_text:
        return []
    results = []
    lines = [l.strip() for l in note_text.splitlines() if l.strip()]
    for line in lines:
        parsed = _parse_single_line_for_date(line)
        if parsed:
            month_num, day, formatted_date, event_type, subject_name, hebrew_year = parsed
            results.append((month_num, day, formatted_date, event_type, subject_name, hebrew_year))
    return results


def parse_gregorian_partial_dates_from_note(note_text):
    if not note_text:
        return []
    results = []
    for line in note_text.splitlines():
        line = line.strip()
        if not line or _parse_single_line_for_date(line):
            continue
        parsed = _parse_gregorian_partial_date(line)
        if parsed:
            results.append(parsed)
    return results


def _match_gregorian_month_day(target_hebrew_dates_map, month, day):
    matches = []
    for gdate in target_hebrew_dates_map.values():
        if isinstance(gdate, date) and gdate.month == month and gdate.day == day:
            matches.append(gdate)
    return matches


def get_upcoming_contact_events(target_hebrew_dates_map):
    service = get_people_service()
    if not service:
        logger.info("Google People API service unavailable. Skipping contact sync.")
        return []

    contact_events = []
    seen = set()

    def _add(gdate, label, display_name, event_type, resource_name, source_contact=None, phone=None, origin_hebrew_year=None):
        id_field = resource_name
        if source_contact and source_contact != display_name:
            id_field = f"{resource_name}::{source_contact}"
        key = (id_field, gdate, event_type, display_name)
        if key in seen:
            return
        seen.add(key)
        contact_events.append((gdate, label, display_name, event_type, id_field, phone or "", origin_hebrew_year))

    try:
        page_token = None
        while True:
            results = service.people().connections().list(
                resourceName='people/me',
                pageSize=1000,
                personFields='names,biographies,birthdays,events,phoneNumbers',
                pageToken=page_token
            ).execute()

            for person in results.get('connections', []):
                resource_name = person.get('resourceName', '')
                names = person.get('names', [])
                contact_name = names[0].get('displayName') if names else "Unknown Contact"
                phone = primary_phone(person)

                for bio in person.get('biographies', []) or []:
                    note = bio.get('value', '')
                    for item in parse_hebrew_date_and_event_type_from_note(note):
                        month_num, day, formatted_date_str, event_type, subject_name, origin_hy = item
                        hebrew_key = (month_num, day)
                        if hebrew_key in target_hebrew_dates_map:
                            gdate = target_hebrew_dates_map[hebrew_key]
                            if subject_name and not _is_relationship_label(subject_name):
                                _add(gdate, formatted_date_str, subject_name, event_type, resource_name, source_contact=contact_name, phone=phone, origin_hebrew_year=origin_hy)
                            else:
                                _add(gdate, formatted_date_str, contact_name, event_type, resource_name, phone=phone, origin_hebrew_year=origin_hy)

                    for month, day, event_type, subject_name in parse_gregorian_partial_dates_from_note(note):
                        for gdate in _match_gregorian_month_day(target_hebrew_dates_map, month, day):
                            label = f"{day:02d}/{month:02d}"
                            if subject_name and not _is_relationship_label(subject_name):
                                _add(gdate, label, subject_name, event_type, resource_name, source_contact=contact_name, phone=phone)
                            else:
                                _add(gdate, label, contact_name, event_type, resource_name, phone=phone)

                for bday in person.get('birthdays', []) or []:
                    d = bday.get('date') or {}
                    month, day = d.get('month'), d.get('day')
                    if not month or not day:
                        continue
                    for gdate in _match_gregorian_month_day(target_hebrew_dates_map, int(month), int(day)):
                        _add(gdate, f"{int(day):02d}/{int(month):02d}", contact_name, "BIRT", resource_name, phone=phone)

                for ev in person.get('events', []) or []:
                    d = ev.get('date') or {}
                    month, day = d.get('month'), d.get('day')
                    if not month or not day:
                        continue
                    ev_type_raw = (ev.get('type') or '').lower()
                    if 'anni' in ev_type_raw or 'wedding' in ev_type_raw or 'marriage' in ev_type_raw:
                        event_type = "MARR"
                    elif 'death' in ev_type_raw or 'yahrzeit' in ev_type_raw:
                        event_type = "DEAT"
                    else:
                        event_type = "BIRT"
                    for gdate in _match_gregorian_month_day(target_hebrew_dates_map, int(month), int(day)):
                        _add(gdate, f"{int(day):02d}/{int(month):02d}", contact_name, event_type, resource_name, phone=phone)

            page_token = results.get('nextPageToken')
            if not page_token:
                break
    except HttpError as error:
        logger.error(f"Google People API request failed: {error}")
    except Exception as e:
        logger.error(f"Unexpected error while fetching Google Contacts: {e}")

    return contact_events
