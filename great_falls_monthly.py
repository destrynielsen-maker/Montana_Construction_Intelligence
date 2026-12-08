"""Collect dated building permits from Great Falls' monthly fee listings."""

from calendar import monthrange
from collections import defaultdict
from datetime import date, datetime, timedelta
from html import unescape
from http.client import IncompleteRead
from io import BytesIO
import re
from urllib.parse import urljoin

from pypdf import PdfReader
from pypdf.errors import PdfReadError


REPORT_LINK = re.compile(
    r'href="(/DocumentCenter/View/\d+/\d{4}-(?:Current|Year-End)-Permit-Valuations?[^"]*)"'
    r'[^>]*>\s*(\d{4}) (Current|Year End) Permit Valuations?\s*</a>',
    re.I,
)
PERIOD = re.compile(r"(?m)^Issued Date:\s*(\d{2}/\d{2}/\d{4}) thru (\d{2}/\d{2}/\d{4})\s*$")
PAGE = re.compile(r"(?m)^Page (\d+) of (\d+) (\d{2}/\d{2}/\d{4})\s+\d{1,2}:\d{2} [ap]m\s*$")
ENTRY = re.compile(r"(?m)^([A-Z]{2,5}-\d+-20\d{2})\s+(\d{2}/\d{2}/\d{4})\b")
CATEGORY = re.compile(r"(?m)^(?:Building \((?:Commercial|Residential)\) |[A-Za-z]+ )?(B-[^\n]+)\s*$")
ROW_START = re.compile(r"(?m)^[A-Z]{2,5}-\d+-20\d{2}\b")
SITE = re.compile(r"(?m)^(\d[^\n]*\S)\s*\nGREAT FALLS, MT (594\d{2})\s*\nTotal:")
WORK = re.compile(r"\bDue:[^\n]*\n(.*?)Value:\s*\$([\d,.]+)\s*\nSquare Footage:", re.S)
EXCLUSIONS = re.compile(r"\b(?:ADU|accessory dwelling|garage only|foundation only|addition to|remodel)\b", re.I)
PRIMARY_HOME = re.compile(r"\b(?:single[- ]family|new (?:home|house|dwelling|residence))\b", re.I)
PRIMARY_MULTI = re.compile(r"\b(?:new|construct\w*|creation|build\w*)\b.*\b(?:\d+[- ]?plex|apartments?)\b", re.I)
MAX_REPORT = 35_000_000


def civil_date(value):
    return datetime.strptime(value, "%m/%d/%Y").date()


def report_pages(payload):
    if len(payload) > MAX_REPORT or not payload.startswith(b"%PDF-"):
        raise RuntimeError("Great Falls annual file is not a valid-sized PDF")
    reports = defaultdict(list)
    try:
        for number, page in enumerate(PdfReader(BytesIO(payload)).pages, start=1):
            content = page.extract_text()
            period = PERIOD.search(content)
            if not period:
                continue
            footer = PAGE.search(content)
            if not footer or "Permit Number Issued Date Issued To Address" not in content:
                raise RuntimeError("Great Falls monthly issue listing is missing its page or column labels")
            first, last = map(civil_date, period.groups())
            if first.day != 1 or last != first.replace(day=monthrange(first.year, first.month)[1]):
                raise RuntimeError("Great Falls issue listings must cover a complete calendar month")
            reports[first].append((int(footer[1]), int(footer[2]), number, last, content))
    except PdfReadError as error:
        raise RuntimeError("Great Falls annual permit PDF could not be read") from error
    if not reports:
        raise RuntimeError("Great Falls annual permit PDF contains no monthly issued reports")
    return reports


def parse_month(pages, first, url):
    total = pages[0][1]
    if (len(pages) != total or [page[0] for page in pages] != list(range(1, total + 1))
            or any(page[1] != total for page in pages)):
        raise RuntimeError("Great Falls monthly issue report pages did not reconcile")
    seen = set()
    qualified = []
    for _, _, physical_page, last, content in pages:
        entries = list(ENTRY.finditer(content))
        if len(entries) != len(ROW_START.findall(content)):
            raise RuntimeError("Great Falls monthly listing has a permit without a verifiable issue date")
        categories = list(CATEGORY.finditer(content))
        workclass = ""
        for index, entry in enumerate(entries):
            while categories and categories[0].start() < entry.start():
                workclass = categories.pop(0)[1].strip()
            key = entry[1]
            issued = civil_date(entry[2])
            if key in seen or not first <= issued <= last:
                raise RuntimeError("Great Falls monthly permit IDs or issue dates did not reconcile")
            seen.add(key)
            is_home = key.startswith("BLDR-") and workclass == "B-Single Family New"
            is_multi = key.startswith("BLDC-") and workclass == "B-Residential Multi Family - New"
            if not (is_home or is_multi):
                continue
            stop = entries[index + 1].start() if index + 1 < len(entries) else len(content)
            detail = content[entry.end():stop]
            site, work = SITE.search(detail), WORK.search(detail)
            if not site or not work:
                raise RuntimeError(f"Great Falls report could not verify location or work for {key}")
            description = " ".join(work[1].split())
            primary = PRIMARY_HOME if is_home else PRIMARY_MULTI
            if not primary.search(description) or EXCLUSIONS.search(description):
                continue
            party = detail[:site.start()].strip()
            contractor = " ".join(party.removeprefix("Contractor:").split()) if party.startswith("Contractor:") else None
            qualified.append(({
                "number": key,
                "issued": issued.isoformat(),
                "address": f"{site[1]}, Great Falls, MT {site[2]}",
                "description": description,
                "permit_type": workclass,
                "source_status": "Issued",
                "contractor": contractor,
                "valuation": work[2],
                "classification": "SINGLE_FAMILY" if is_home else "MULTIFAMILY",
            }, f"{url}#page={physical_page}"))
    return seen, qualified


def read_reports(config, start, end, request, coverage):
    index = config["source_url"]
    with request(index) as response:
        html = unescape(response.read().decode("utf-8"))
    links = {}
    for path, year, kind in REPORT_LINK.findall(html):
        links.setdefault(int(year), {})[kind.casefold()] = urljoin(index, path)
    monthly = {}
    for year in range(start.year, end.year + 1):
        candidates = links.get(year, {})
        url = candidates.get("year end") or candidates.get("current")
        if not url:
            continue
        try:
            with request(url) as response:
                reports = report_pages(response.read(MAX_REPORT + 1))
        except IncompleteRead as error:
            raise RuntimeError("Great Falls annual issue report download was incomplete") from error
        monthly.update({first: (pages, url) for first, pages in reports.items()
                        if first.year == year and pages[0][3] >= start and pages[0][3] <= end})
    periods = sorted(monthly)[-2:]
    if not periods:
        raise RuntimeError("Great Falls index has no complete issue period in the current window")
    if len(periods) == 2 and monthly[periods[0]][0][0][3] + timedelta(days=1) != periods[1]:
        raise RuntimeError("Great Falls annual report has a missing month between issued periods")
    coverage.update(start=periods[0], end=monthly[periods[-1]][0][0][3])
    seen = set()
    for first in periods:
        pages, url = monthly[first]
        ids, qualified = parse_month(pages, first, url)
        if ids & seen:
            raise RuntimeError("Great Falls annual issue report repeats an official ID across two months")
        seen.update(ids)
        yield from qualified
