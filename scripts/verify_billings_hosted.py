"""Verify Billings source controls and a failed refresh in a disposable copy."""

import argparse
import csv
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urljoin
from xml.etree import ElementTree

from billings_weekly import MAX_PDF, parse_report, pdf_text
import collect


REPORTS = {
    date(2026, 11, 7): ("19894", 11),
    date(2026, 11, 15): ("19909", 4),
    date(2026, 11, 21): ("19931", 11),
    date(2026, 11, 28): ("19940", 13),
}
QUALIFYING = {
    "PR2603709": ("2026-11-04", "RESIDENTIAL"),
    "PR2603717": ("2026-11-04", "SINGLE_FAMILY"),
    "PR2600346": ("2026-11-23", "MULTIFAMILY"),
    "PR2600347": ("2026-11-23", "MULTIFAMILY"),
    "PR2600348": ("2026-11-23", "MULTIFAMILY"),
}
LOFTS = {f"PR260{number}": street for number, street in enumerate(
    (207, 231, 225, 219, 213, 237, 243, 255, 261, 267, 291, 297, 303, 285, 279, 273, 249), start=2533
)}
IDENTITY = ("key", "issuer", "permit_number", "issue_date", "classification", "source_url")
HISTORY_FIELDS = {"first_observed_at", "last_observed_at", "revisions"}


def verify(condition, message):
    if not condition:
        raise RuntimeError(message)


def identity(row):
    return tuple(row[field] for field in IDENTITY)


def verify_official_reports(source):
    seen = set()
    qualified = {}
    totals = {}
    for period, (item_id, count) in REPORTS.items():
        url = urljoin(source["source_url"], f"/Archive/ViewFile/Item/{item_id}")
        with collect.request(url) as response:
            records = parse_report(pdf_text(response.read(MAX_PDF + 1)), period)
        verify(len(records) == count, f"Unexpected issued count in official Billings PDF {item_id}")
        verify(not seen.intersection(records), f"A permit repeated across Billings weekly reports at {item_id}")
        seen.update(records)
        totals[url] = len(records)
        qualified.update({
            number: (row["issued"], row["classification"])
            for number, row in records.items() if row["classification"]
        })
    verify(len(seen) == 39 and qualified == QUALIFYING, "Billings archived issue scope did not match official controls")
    url = urljoin(source["source_url"], "/Archive/ViewFile/Item/19979")
    with collect.request(url) as response:
        text = pdf_text(response.read(MAX_PDF + 1))
    rows = parse_report(text, date(2026, 12, 12))
    verify(len(rows) == 24 and not seen.intersection(rows), "Billings Dec 12 edition did not reconcile")
    verify(parse_report(text, date(2026, 12, 12)) == rows, "Billings Dec 12 replay changed")
    verify({key for key, row in rows.items() if row["classification"]} == set(LOFTS),
           "Unexpected primary permits in Billings Dec 12 report")
    for key, street in LOFTS.items():
        row = rows[key]
        verify(row["issued"] == "2026-12-11" and row["classification"] == "MULTIFAMILY"
               and row["address"] == f"{street} SIOUX LN, BILLINGS, MT 59105"
               and row["project_name"] == f"LB Lofts Apartments - {street} Sioux Lane"
               and row["contractor"] == "LANGLAS & ASSOC., INC.", f"Billings source mismatch for {key}")
    totals[url] = len(rows)
    return totals


def verify_outputs(public, baseline, preview):
    records = preview["permits"]
    identities = [identity(row) for row in records]
    verify(len(set(identities)) == len(records) and len({row["key"] for row in records}) == len(records),
           "The hosted preview has duplicate permit identities")
    verify({identity(row) for row in baseline["permits"]} <= set(identities),
           "The hosted preview lost or altered an existing Montana record")
    billings = {
        row["permit_number"]: (row["issue_date"], row["classification"])
        for row in records if row["issuer"] == "Billings" and "2026-11-03" <= row["issue_date"] <= "2026-11-28"
    }
    verify(billings == QUALIFYING, "The hosted released shape does not match the five Billings controls")
    lofts = {row["permit_number"] for row in records if row["issuer"] == "Billings"
             and row["issue_date"] == "2026-12-11" and row["classification"] == "MULTIFAMILY"}
    verify(set(LOFTS) <= lofts, "Billings Dec 11 apartment issues missing from hosted preview")
    with (public / "data/permits.csv").open(encoding="utf-8-sig", newline="") as target:
        verify([identity(row) for row in csv.DictReader(target)] == identities,
               "Hosted permit CSV does not match JSON")
    for name, category in collect.FEEDS.items():
        rows = [row for row in records if category is None or row["classification"] == category][:200]
        items = ElementTree.parse(public / f"feeds/{name}.xml").findall("./channel/item")
        actual = [(item.findtext("guid"), parsedate_to_datetime(item.findtext("pubDate")).date().isoformat(), item.findtext("link"))
                  for item in items]
        expected = [(row["key"], row["issue_date"], row["source_url"]) for row in rows]
        verify(actual == expected, f"Hosted {name} RSS disagrees with the expected IDs, dates or evidence")


def verify_failed_refresh(config, data, public, preview, issuer):
    before = preview["permits"]
    before_health = collect.previous_sources(collect.load_json(data / "source-health.json", {}))
    observed = datetime.fromisoformat(preview["generated_at"]) + timedelta(seconds=1)

    def replay(source, start, end, civil_timezone, coverage=None):
        if source["issuer"] == issuer:
            raise OSError(f"isolated {issuer} PDF read failure")
        if coverage is not None:
            health = before_health[source["issuer"]]
            coverage.update(
                start=date.fromisoformat(health["coverage_start"]),
                end=date.fromisoformat(health["coverage_end"]),
                latest=date.fromisoformat(health["latest_official_record_date"]),
            )
        return {
            row["key"]: {key: value for key, value in row.items() if key not in HISTORY_FIELDS}
            for row in before if row["issuer"] == source["issuer"]
        }

    with TemporaryDirectory() as temporary:
        target = Path(temporary)
        copied_data, copied_public = target / "data", target / "public"
        copied_data.mkdir()
        for name in ("permits.json", "source-health.json"):
            copy2(data / name, copied_data / name)
        with patch("collect.pull", side_effect=replay):
            result = collect.run(config, copied_data, copied_public, timestamp=observed)
        after_health = collect.previous_sources(result)
        after = collect.load_json(copied_public / "data/permits.json", {})["permits"]
        verify([identity(row) for row in before] == [identity(row) for row in after],
               f"An isolated {issuer} failure changed retained Montana identities")
        verify([row for row in before if row["issuer"] == issuer] ==
               [row for row in after if row["issuer"] == issuer],
               f"An isolated {issuer} failure changed its last successful records")
        current = after_health[issuer]
        verify(current["status"] == "failed" and all(
            row["status"] == "successful" for name, row in after_health.items() if name != issuer
        ), f"The simulated failure was not isolated to {issuer}")
        for field in ("last_successful_refresh", "latest_official_record_date", "latest_collected_record_date",
                      "coverage_start", "coverage_end", "retained_count"):
            verify(current[field] == before_health[issuer][field], f"A failed {issuer} refresh changed {field}")
        for name in collect.FEEDS:
            relative = f"feeds/{name}.xml"
            verify((public / relative).read_bytes() == (copied_public / relative).read_bytes(),
                   f"A failed {issuer} refresh changed {name} RSS")
        return len(after)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--public", type=Path, required=True)
    args = parser.parse_args()
    config = collect.load_json(Path("source.json"), {})
    source = next(row for row in collect.configured_sources(config) if row["issuer"] == "Billings")
    reports = verify_official_reports(source)
    baseline = collect.load_json(Path("data/permits.json"), {})
    preview = collect.load_json(args.public / "data/permits.json", {})
    verify_outputs(args.public, baseline, preview)
    retained = {
        issuer: verify_failed_refresh(config, args.data, args.public, preview, issuer)
        for issuer in ("Billings", "Great Falls")
    }
    print(json.dumps({
        "official_report_counts": reports, "total_official_issues": sum(reports.values()),
        "november_controls": QUALIFYING, "december_controls": sorted(LOFTS), "previous_records": len(baseline["permits"]),
        "records_retained_after_each_isolated_failure": retained,
    }))


if __name__ == "__main__":
    main()
