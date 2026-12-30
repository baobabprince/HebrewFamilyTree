from datetime import timedelta
from urllib.parse import quote
from gedcom.parser import Parser
from .localization import get_translation
from .phone_utils import format_tel_href
from .hebcal_api import get_hebrew_year_from_api

ANAFIM_BASE = "https://baobabprince.github.io/anafim/"


def make_person_link(name, gedcom_id=None, phone=None):
    """
    Return a Markdown link for the person name.

    - Family-tree people: link to anafim (GitHub Pages).
    - Google Contacts with a phone number: tel: link for quick dialing.
    - Google Contacts without a phone: plain text (no anafim page).
    """
    if not name:
        return name or ""

    # Contacts outside the family tree
    if isinstance(gedcom_id, str) and gedcom_id.startswith("people/"):
        if phone:
            href = format_tel_href(phone)
            if href:
                return f"[📞 {name}](tel:{href})"
        return str(name)

    use_id = (
        gedcom_id
        and isinstance(gedcom_id, str)
        and "," not in gedcom_id
    )
    if use_id:
        url = f"{ANAFIM_BASE}?id={quote(gedcom_id)}"
    else:
        url = f"{ANAFIM_BASE}?q={quote(str(name))}"

    return f"[{name}]({url})"


def get_relationship(p1_id, p2_id, parser: Parser, lang="he"):
    """
    Determines the direct relationship between two individuals in the family tree.

    This function checks for parent-child, child-parent, and spousal relationships
    by examining the family (`FAM`) records associated with each individual.

    Args:
        p1_id (str): The GEDCOM pointer ID of the first person.
        p2_id (str): The GEDCOM pointer ID of the second person.
        parser (Parser): The initialized GEDCOM parser instance containing the
                         parsed family tree.

    Returns:
        str: A string describing the relationship (e.g., "husband (of)",
             "father (of)", "son (of)", "relative"). Returns
             "unknown/non-individual" if one of the IDs is not a valid
             individual.
    """
    # Helper to find a specific sub-element (like FAMC) by tag
    def find_sub_element(element, tag):
        for child in element.get_child_elements():
            if child.get_tag() == tag:
                return child
        return None

    def get_husband_and_wife_ids(family):
        husband_id = None
        wife_id = None
        for child in family.get_child_elements():
            if child.get_tag() == 'HUSB':
                husband_id = child.get_value()
            elif child.get_tag() == 'WIFE':
                wife_id = child.get_value()
        return husband_id, wife_id

    # Get the individual elements
    try:
        p1 = parser.get_element_dictionary()[p1_id]
        p2 = parser.get_element_dictionary()[p2_id]
    except KeyError:
        return "unknown/non-individual"

    # --- Check 1: Spouses ---
    p1_families_as_spouse = parser.get_families(p1)
    for family in p1_families_as_spouse:
        husband_id, wife_id = get_husband_and_wife_ids(family)
        if husband_id and wife_id:
            if (p1.get_pointer() == husband_id and p2.get_pointer() == wife_id) or \
               (p1.get_pointer() == wife_id and p2.get_pointer() == husband_id):
                if p1.get_gender() == "M":
                    return get_translation(lang, "husband_of")
                else:
                    return get_translation(lang, "wife_of")

    # --- Check 2: p1 is Parent of p2 (Look up p2's FAMC) ---
    p2_famc_element = find_sub_element(p2, 'FAMC')
    if p2_famc_element:
        famc_id = p2_famc_element.get_value()
        p2_child_family = parser.get_element_dictionary().get(famc_id)

        if p2_child_family:
            husband_id, wife_id = get_husband_and_wife_ids(p2_child_family)

            if husband_id and p1.get_pointer() == husband_id:
                return get_translation(lang, "father_of")
            if wife_id and p1.get_pointer() == wife_id:
                return get_translation(lang, "mother_of")

    # --- Check 3: p2 is Parent of p1 (Look up p1's FAMC) ---
    p1_famc_element = find_sub_element(p1, 'FAMC')
    if p1_famc_element:
        famc_id = p1_famc_element.get_value()
        p1_child_family = parser.get_element_dictionary().get(famc_id)

        if p1_child_family:
            husband_id, wife_id = get_husband_and_wife_ids(p1_child_family)

            if (husband_id and p2.get_pointer() == husband_id) or \
               (wife_id and p2.get_pointer() == wife_id):
                if p1.get_gender() == "M":
                    return get_translation(lang, "son_of")
                else:
                    return get_translation(lang, "daughter_of")

    return get_translation(lang, "relative")


def get_parents_names(person_id, parser: Parser, id2name, lang="he"):
    """
    Returns a comma-separated string of the person's parents' display names,
    or an empty string if parents cannot be resolved.
    """
    if not person_id or "," in str(person_id):
        return ""

    # Contact resource names are not GEDCOM IDs
    if isinstance(person_id, str) and person_id.startswith("people/"):
        return ""

    try:
        person = parser.get_element_dictionary()[person_id]
    except KeyError:
        return ""

    famc_id = None
    for child in person.get_child_elements():
        if child.get_tag() == "FAMC":
            famc_id = child.get_value()
            break

    if not famc_id:
        return ""

    family = parser.get_element_dictionary().get(famc_id)
    if not family:
        return ""

    father_id = None
    mother_id = None
    for child in family.get_child_elements():
        if child.get_tag() == "HUSB":
            father_id = child.get_value()
        elif child.get_tag() == "WIFE":
            mother_id = child.get_value()

    parent_names = []
    if father_id:
        parent_names.append(id2name.get(father_id, father_id))
    if mother_id:
        parent_names.append(id2name.get(mother_id, mother_id))

    return ", ".join(parent_names)


def _get_individual_details(individual_details, name, gedcom_id):
    """
    Look up birth/death/gender for a person.

    Prefer the GEDCOM ID (so duplicate names do not collide). Fall back to
    display name only for legacy callers or contact events that have no ID.
    """
    if gedcom_id and isinstance(gedcom_id, str) and "," not in gedcom_id and not gedcom_id.startswith("people/"):
        details = individual_details.get(gedcom_id)
        if details is not None:
            return details
    # Fallback: by name (or for contacts). When details are keyed by ID this
    # will usually miss, which is fine — age will simply be omitted.
    return individual_details.get(name, {})



def _elapsed_years(event_gregorian, start_gregorian_year=None, start_hebrew_year=None,
                   event_hebrew_year=None):
    """
    Years elapsed from a start year to the event date.

    Prefer Hebrew years when both sides are available (correct across
    Gregorian leap years and Hebrew year boundaries). Fall back to
    Gregorian year subtraction.
    """
    if start_hebrew_year is not None:
        hy = event_hebrew_year
        if hy is None and event_gregorian is not None:
            hy = get_hebrew_year_from_api(event_gregorian)
        if hy is not None:
            return hy - start_hebrew_year
    if start_gregorian_year is not None and event_gregorian is not None:
        return event_gregorian.year - start_gregorian_year
    return None


def _age_at_death(birth_gregorian_year, death_gregorian_year,
                  birth_hebrew_year=None, death_hebrew_year=None):
    """Age at death in years; prefer Hebrew year difference."""
    if birth_hebrew_year is not None and death_hebrew_year is not None:
        return death_hebrew_year - birth_hebrew_year
    if birth_gregorian_year is not None and death_gregorian_year is not None:
        return death_gregorian_year - birth_gregorian_year
    return None


def build_issue_body(enriched_list, id2name, today_gregorian, distance_threshold, person_id, parser, individual_details, family_details, lang="he"):
    """
    Constructs the Markdown body for the GitHub issue.

    This function formats a list of upcoming events into a human-readable
    Markdown string. It includes emojis, age calculations, and the genealogical
    path from the `PERSONID` if the distance exceeds the threshold.

    For yahrzeit (DEAT) events, parents' names are included when available.

    Only the main person name is rendered as a Markdown link to anafim
    (GitHub Pages) when the person is in the family tree. Contacts outside
    the tree are shown as plain text with no link.

    When a Google Contacts event includes a phone number, the person name
    itself is a tel: link for quick dialing on mobile.
    """
    issue_body = (
        f"## {get_translation(lang, 'upcoming_hebrew_dates')} "
        f"({today_gregorian.strftime('%Y-%m-%d')} - "
        f"{(today_gregorian + timedelta(days=7)).strftime('%Y-%m-%d')})\n\n"
    )

    # sort by date (closest first), then by distance
    enriched_list.sort(key=lambda t: (t[2], t[0]))

    visible_events = []
    for item in enriched_list:
        event_type = item[5]
        if event_type == "MARR":
            name = item[4]
            family_info = family_details.get(name, {})
            if family_info.get("is_divorced", False) or family_info.get("divorce_year") is not None:
                continue
        visible_events.append(item)

    counts = {
        "BIRT": sum(1 for item in visible_events if item[5] == "BIRT"),
        "MARR": sum(1 for item in visible_events if item[5] == "MARR"),
        "DEAT": sum(1 for item in visible_events if item[5] == "DEAT"),
    }
    if visible_events:
        issue_body += get_translation(
            lang,
            "event_summary",
            count=len(visible_events),
            birthdays=counts["BIRT"],
            anniversaries=counts["MARR"],
            yahrzeits=counts["DEAT"],
        )

    events_by_day = {}
    for item in visible_events:
        gregorian_date = item[2]
        events_by_day.setdefault(gregorian_date, []).append(item)

    for gregorian_date, day_events in events_by_day.items():
        hebrew_weekday = get_translation(lang, gregorian_date.strftime('%A').lower())
        issue_body += get_translation(
            lang,
            "day_header",
            hebrew_weekday=hebrew_weekday,
            gregorian_date=gregorian_date.strftime('%Y-%m-%d'),
        )

        for item in day_events:
            # Support legacy 6-tuples, 7-tuples (gedcom_id), and 8-tuples (phone)
            phone = ""
            if len(item) >= 8:
                dist, path, gregorian_date, original_date_str_parsed, name, event_type, gedcom_id, phone = item[:8]
            elif len(item) >= 7:
                dist, path, gregorian_date, original_date_str_parsed, name, event_type, gedcom_id = item[:7]
            else:
                dist, path, gregorian_date, original_date_str_parsed, name, event_type = item[:6]
                gedcom_id = path[-1] if path else None

            event_name = get_translation(lang, event_type.lower())

            # --- Emojis and Age ---
            emoji = ""
            age_str = ""
            if event_type == "BIRT":
                details = _get_individual_details(individual_details, name, gedcom_id)
                birth_year = details.get("birth_year")
                death_year = details.get("death_year")
                birth_hy = details.get("birth_hebrew_year")
                death_hy = details.get("death_hebrew_year")
                gender = details.get("gender", "M")

                if death_year and birth_year:
                    emoji = "🕯️"
                    age_at_death = _age_at_death(birth_year, death_year, birth_hy, death_hy)
                    years_since_birth = _elapsed_years(
                        gregorian_date, birth_year, birth_hy
                    )
                    key = "deceased_birthday_age_details_female" if gender == "F" else "deceased_birthday_age_details_male"
                    age_str = get_translation(lang, key, age_at_death=age_at_death, years_since_birth=years_since_birth)
                elif birth_year or birth_hy:
                    emoji = "🎂"
                    age = _elapsed_years(gregorian_date, birth_year, birth_hy)
                    age_str = get_translation(lang, "birthday_age", age=age)
                else:
                    emoji = "🎂"

            elif event_type == "DEAT":
                emoji = "🪦"
                details = _get_individual_details(individual_details, name, gedcom_id)
                birth_year = details.get("birth_year")
                death_year = details.get("death_year")
                birth_hy = details.get("birth_hebrew_year")
                death_hy = details.get("death_hebrew_year")
                gender = details.get("gender", "M")

                if death_year or death_hy:
                    years_since_death = _elapsed_years(
                        gregorian_date, death_year, death_hy
                    )
                    if birth_year or birth_hy:
                        age_at_death = _age_at_death(birth_year, death_year, birth_hy, death_hy)
                        key = "yahrzeit_age_details_female" if gender == "F" else "yahrzeit_age_details_male"
                        age_str = get_translation(lang, key, age_at_death=age_at_death, years_since_death=years_since_death)
                    else:
                        key = "yahrzeit_years_only_female" if gender == "F" else "yahrzeit_years_only_male"
                        age_str = get_translation(lang, key, years_since_death=years_since_death)
            elif event_type == "MARR":
                family_info = family_details.get(name, {})
                is_divorced = family_info.get("is_divorced", False) or family_info.get("divorce_year") is not None
                if is_divorced:
                    continue

                emoji = "💑"
                marriage_year = family_info.get("marriage_year")
                husband_death_year = family_info.get("husband_death_year")
                wife_death_year = family_info.get("wife_death_year")

                marriage_hy = family_info.get("marriage_hebrew_year")
                if marriage_year or marriage_hy:
                    if husband_death_year or wife_death_year:
                        first_death_year = min(filter(None, [husband_death_year, wife_death_year]))
                        if marriage_year and first_death_year >= marriage_year:
                            marriage_duration = first_death_year - marriage_year
                            age_str = get_translation(lang, "anniversary_deceased", marriage_duration=marriage_duration)
                    else:
                        years_married = _elapsed_years(
                            gregorian_date, marriage_year, marriage_hy
                        )
                        age_str = get_translation(lang, "anniversary_married", years_married=years_married)

            linked_name = make_person_link(name, gedcom_id, phone=phone)

            issue_body += get_translation(
                lang,
                "event_header",
                emoji=emoji,
            )
            issue_body += get_translation(
                lang,
                "hebrew_date_label",
                original_date_str_parsed=original_date_str_parsed,
            )
            issue_body += get_translation(lang, "event_type_label", event_name=event_name)
            issue_body += get_translation(lang, "person_family_label", name=linked_name, age_str=age_str)

            if event_type == "DEAT":
                parents = get_parents_names(gedcom_id, parser, id2name, lang)
                if parents:
                    issue_body += get_translation(lang, "parents_label", parents=parents)

            if gedcom_id and isinstance(gedcom_id, str) and gedcom_id.startswith("people/"):
                if "::" in gedcom_id:
                    _, source_contact = gedcom_id.split("::", 1)
                    relationship_label = get_translation(lang, "friends_via", contact_name=source_contact)
                else:
                    relationship_label = get_translation(lang, "friends")
                issue_body += get_translation(lang, "path_label", readable_path=relationship_label)
            elif person_id and dist is not None and dist > distance_threshold and path:
                path_parts = []
                reversed_path = list(reversed(path))
                for i in range(len(reversed_path) - 1):
                    p1_id = reversed_path[i]
                    p2_id = reversed_path[i+1]
                    p1_name = id2name.get(p1_id, p1_id)
                    relationship = get_relationship(p1_id, p2_id, parser, lang)
                    path_parts.append(f"{p1_name} ({relationship})")

                last_id = reversed_path[-1]
                last_name = id2name.get(last_id, last_id)
                path_parts.append(last_name)
                readable_path = " ".join(path_parts)
                issue_body += get_translation(lang, "distance_label", dist=dist)
                issue_body += get_translation(lang, "path_label", readable_path=readable_path)
            issue_body += "\n"

    return issue_body
