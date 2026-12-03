"""
Generic parser: turns any HTML <table> into a list of dicts keyed by
column header, instead of relying on fixed column positions. This
matters because PrestoSports (and similar platforms) label columns like
"ab (At Bats)" -- we take the text before " (" as the canonical key
("ab"), so parsing survives minor header wording changes as long as the
short stat abbreviation stays the same, which it reliably does across
that platform's client sites.
"""

from bs4 import BeautifulSoup
import re


def _clean_header_text(text: str) -> str:
    """Strips sort-arrow icon text that some sites embed directly into
    whichever column is the currently-active sort column -- confirmed
    real example: the Cape Cod League site rendered an ERA header as
    'caret-upcaret-downERA' (no space), which silently broke key lookup
    since the computed key became 'CARET-UPCARET-DOWNERA' instead of
    'ERA'. Since different pages likely default-sort by different
    columns, this could affect ANY column depending on which one
    happens to be sorted at fetch time -- not just ERA specifically."""
    return re.sub(r"(caret-up|caret-down)+", "", text, flags=re.IGNORECASE)


def _dedupe_consecutive(items: list) -> list:
    """Collapses consecutive exact-duplicate entries. Confirmed real-world
    cause: some stat sites duplicate header cells (and possibly certain
    body cells) verbatim -- e.g. a 'pinned column' UI pattern rendering
    the same label/value twice in a row for layout purposes. Without this,
    a doubled header row silently mismatches the real body row's cell
    count, causing every data row to be skipped."""
    result = []
    for item in items:
        if not result or result[-1] != item:
            result.append(item)
    return result


def parse_table_to_dicts(table) -> list[dict]:
    header_row = table.find("tr")
    if header_row is None:
        return []
    raw_headers = [_clean_header_text(cell.get_text(" ", strip=True)) for cell in header_row.find_all(["th", "td"])]
    headers = _dedupe_consecutive([h.split(" (")[0].split(" ")[0].strip().upper() for h in raw_headers])

    rows = []
    for tr in table.find_all("tr")[1:]:
        cells = tr.find_all(["td", "th"])
        if not cells:
            continue
        raw_values = [c.get_text(" ", strip=True) for c in cells]

        if len(raw_values) == len(headers):
            values = raw_values
        else:
            # Body row might ALSO duplicate cells the same way the header
            # did -- try deduping it the same way before giving up.
            deduped_values = _dedupe_consecutive(raw_values)
            if len(deduped_values) == len(headers):
                values = deduped_values
            else:
                # Last resort: align as many as we can rather than silently
                # dropping the whole row. zip() stops at the shorter list,
                # so this keeps whatever lines up and drops only the extra.
                values = deduped_values if len(deduped_values) < len(raw_values) else raw_values

        rows.append(dict(zip(headers, values)))
    return rows


def find_table_by_headers(soup: BeautifulSoup, required: list[str], forbidden: list[str] = ()):
    """Find the first table whose header row contains ALL `required`
    substrings and NONE of the `forbidden` ones, matched as whole words
    (not raw substrings) so short abbreviations like "IP" don't false-
    positive match inside unrelated words like "TRIPLES". Case-insensitive."""
    import re

    def contains_word(header_text: str, word: str) -> bool:
        return re.search(rf"\b{re.escape(word)}\b", header_text) is not None

    required = [r.upper() for r in required]
    forbidden = [f.upper() for f in forbidden]
    for table in soup.find_all("table"):
        header_row = table.find("tr")
        if header_row is None:
            continue
        # Use each header cell's text BEFORE the parenthetical (e.g. "AB (At Bats)" -> "AB")
        # as its own word, plus the full cell text, so both short codes and long labels match.
        cell_texts = [_clean_header_text(c.get_text(" ", strip=True)).upper() for c in header_row.find_all(["th", "td"])]
        short_forms = [c.split(" (")[0].strip() for c in cell_texts]
        header_text = " ".join(cell_texts + short_forms)

        if all(contains_word(header_text, r) for r in required) and \
           not any(contains_word(header_text, f) for f in forbidden):
            return table
    return None


def print_structure_diagnostic(soup: BeautifulSoup, url: str):
    """When no matching <table> is found, this digs into what IS on the
    page so we can tell what's actually going on instead of guessing
    blind. Checks for real <table> content, then common React/JS-app
    div-based "table" patterns (role attributes, class names)."""
    print(f"  [diagnostic] {url}")

    tables = soup.find_all("table")
    print(f"    Real <table> elements found: {len(tables)}")
    for i, t in enumerate(tables):
        header_row = t.find("tr")
        header_text = header_row.get_text(" | ", strip=True) if header_row else "(no rows at all)"
        print(f"      Table {i}: header/first row = {header_text[:200]}")

    role_tables = soup.find_all(attrs={"role": "table"})
    role_rows = soup.find_all(attrs={"role": "row"})
    print(f"    Elements with role='table': {len(role_tables)}, role='row': {len(role_rows)}")

    grid_like = [tag for tag in soup.find_all(True, class_=True)
                 if any(kw in " ".join(tag.get("class", [])).lower()
                        for kw in ("table", "grid", "stats-row"))]
    print(f"    Elements with a class containing 'table'/'grid'/'stats-row': {len(grid_like)}")
    if grid_like:
        sample_classes = set(" ".join(tag.get("class", [])) for tag in grid_like[:5])
        print(f"    Sample class names: {sample_classes}")

    body_text = soup.get_text(" ", strip=True)
    print(f"    Total visible text length on page: {len(body_text)} characters")
    if len(body_text) < 500:
        print(f"    Full page text (page is very short, showing all of it): {body_text[:500]}")


def to_int(val: str, default: int = 0) -> int:
    val = (val or "").strip()
    if val in ("", "-", "--"):
        return default
    try:
        return int(val)
    except ValueError:
        return default


def to_float(val: str, default=None):
    val = (val or "").strip()
    if val in ("", "-", "--"):
        return default
    # Some baseball stat sites display averages without a leading zero, e.g. ".304"
    try:
        return float(val)
    except ValueError:
        return default
