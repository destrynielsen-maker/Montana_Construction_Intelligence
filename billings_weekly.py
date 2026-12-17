"""City of Billings row-level weekly issued building permit reports."""

from datetime import datetime, timedelta
from html import unescape
from io import BytesIO
import re
from shutil import which
import subprocess
from urllib.parse import urljoin


ARCHIVE_SECTION = re.compile(
    r"Building Division Weekly Permits Issued:.*?<select\b[^>]*>(.*?)</select>", re.I | re.S,
)
REPORT_OPTION = re.compile(
    r'<option\b[^>]*\bvalue="1_0_0_(\d+)">\s*Building Permit Statistics (\d{6})\s*</option>',
    re.I,
)
PERMIT_ID = re.compile(r"(?:PR\d{7}|BP-\d{2}-\d{5})")
PERMIT_ROW_START = re.compile(r"^(?:PR\d|BP-\d)")
TOTAL = re.compile(r"^\s*Total Permits\s+(\d+)\s*$", re.I | re.M)
HEADERS = ("Building Use", "Date Issued", "Permit Address", "Contractor Name", "Project Name", "Total Valuation")
SINGLE_FAMILY = re.compile(r"\b(?:SFR|SFD|single[-\s]+family)\b", re.I)
NEW_HOMES = "New 1 & 2 Family Dwellings, and Townhouses"
NEW_APARTMENTS = "New Multi-Unit Residential (Apartments)"
NEW_NONRESIDENTIAL = re.compile(
    r"\bnew (?:commercial building|office building|retail building|industrial building|warehouse|hotel)\b",
    re.I,
)
NONRESIDENTIAL_EXCLUSIONS = re.compile(
    r"\b(?:addition|alteration|expansion|remodel|repair|roof|sign|fence|interior|tenant|shell only|foundation only)\b",
    re.I,
)
MAX_PDF = 6_000_000


def archive_reports(html, start, end):
    category = ARCHIVE_SECTION.search(unescape(html))
    if not category:
        raise RuntimeError("Billings weekly permit category is missing")
    reports = {}
    for identifier, encoded_date in REPORT_OPTION.findall(category[1]):
        period = datetime.strptime(encoded_date, "%m%d%y").date()
        if start <= period <= end:
            if period in reports and reports[period] != identifier:
                raise RuntimeError("Billings weekly index contains conflicting report identities")
            reports[period] = identifier
    ordered = sorted(reports.items())
    if not ordered:
        raise RuntimeError("Billings weekly index lists no reports in the requested window")
    if any((right[0] - left[0]).days > 8 for left, right in zip(ordered, ordered[1:])):
        raise RuntimeError("Billings weekly reports have a missing intermediate reporting period")
    return ordered


def classification(use, work, project):
    if use == "MUL" and work == NEW_APARTMENTS:
        return "MULTIFAMILY"
    if use == "RES" and work == NEW_HOMES:
        return "SINGLE_FAMILY" if SINGLE_FAMILY.search(project) else "RESIDENTIAL"
    if use == "COM" and work == "New Commercial":
        if NEW_NONRESIDENTIAL.search(project) and not NONRESIDENTIAL_EXCLUSIONS.search(project):
            return "COMMERCIAL"
    return None


def parse_report(text, period):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    header = " ".join(" ".join(line.replace("_", " ").split()) for line in lines[:2])
    # In the Dec 12 edition only "Use" wraps under the Building column.
    # Require the full column sequence so unrelated continuation text cannot qualify.
    if len(lines) >= 2 and lines[1].casefold() == "use":
        columns = re.split(r" {2,}", lines[0].replace("_", " ").casefold())
        if columns == ["permit number", "building", "permit application", "date issued",
                       "permit address", "owner name", "contractor name", "project name", "total valuation"]:
            columns[1] = "building use"
            header = " ".join(columns)
    if any(expected.casefold() not in header.casefold() for expected in HEADERS):
        raise RuntimeError("Billings issued PDF lacks the expected row labels")
    totals = [int(total) for total in TOTAL.findall(text)]
    if len(totals) != 1:
        raise RuntimeError("Billings issued PDF lacks one printed permit total")
    findings = {}
    for line in lines:
        if not PERMIT_ROW_START.match(line):
            continue
        columns = re.split(r" {2,}", line)
        if len(columns) < 5 or not PERMIT_ID.fullmatch(columns[0]):
            raise RuntimeError("Billings issued PDF contains a malformed permit row")
        number, use, work, issued, address = columns[:5]
        issued = datetime.strptime(issued, "%m/%d/%Y").date()
        if not period - timedelta(days=8) <= issued <= period:
            raise RuntimeError("Billings issue date falls beyond its dated weekly report")
        if number in findings:
            raise RuntimeError("Billings issued PDF repeats a permit")
        contractor, project, valuation = columns[-3:] if len(columns) == 9 else ("", "", None)
        findings[number] = {
            "number": number,
            "issued": issued.isoformat(),
            "address": address,
            "permit_type": work,
            "source_status": "Issued",
            "classification": classification(use, work, project),
            "project_name": project,
            "contractor": contractor,
            "valuation": valuation,
        }
    if len(findings) != totals[0]:
        raise RuntimeError("Billings issued PDF record count disagrees with its printed permit total")
    return findings


def pdf_text(content):
    if not content.startswith(b"%PDF-") or len(content) > MAX_PDF:
        raise RuntimeError("Billings report is not a bounded PDF")
    try:
        from pypdf import PdfReader
    except ImportError:
        decoder = which("pdftotext")
        if not decoder:
            raise RuntimeError("Billings requires an existing pypdf or pdftotext reader") from None
        try:
            result = subprocess.run(
                [decoder, "-layout", "-enc", "UTF-8", "-", "-"],
                input=content, capture_output=True, check=True, timeout=30,
            )
            return result.stdout.decode("utf-8")
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError("Billings issued PDF text could not be read") from exc
    try:
        return "\n".join(page.extract_text(extraction_mode="layout") for page in PdfReader(BytesIO(content)).pages)
    except Exception as exc:
        raise RuntimeError("Billings issued PDF text could not be read") from exc


def read_reports(config, start, end, request, coverage):
    with request(config["source_url"]) as response:
        index = response.read().decode("utf-8")
    reports = archive_reports(index, start, end)
    dates = set()
    result = {}
    for period, item in reports:
        url = urljoin(config["source_url"], f"/Archive/ViewFile/Item/{item}")
        with request(url) as response:
            records = parse_report(pdf_text(response.read(MAX_PDF + 1)), period)
        for key, row in records.items():
            issued = datetime.fromisoformat(row["issued"]).date()
            if not start <= issued <= end:
                continue
            dates.add(issued)
            if not row["classification"]:
                continue
            if key in result and result[key][0] != row:
                raise RuntimeError("Billings weekly reports disagree about a permit")
            result[key] = (row, url)
    if dates:
        coverage.update(start=min(dates), end=reports[-1][0], latest=max(dates))
    else:
        coverage.update(end=reports[-1][0])
    return list(result.values())
