from datetime import date
from io import BytesIO
import unittest
from unittest.mock import Mock, patch

from billings_weekly import NEW_APARTMENTS, NEW_HOMES, archive_reports, parse_report, read_reports
from collect import make_health


HEADER = "Permit Number  Building Use  Application Type  Date Issued  Permit Address  Owner Name  Contractor Name  Project Name  Total Valuation"
WEEK = date(2026, 11, 28)
ARCHIVE = """Building Division Weekly Permits Issued:<select>
<option value="1_0_1_19940"> Most Recent Archive Item</option>
<option value="1_0_0_19940">Building Permit Statistics 112826 </option>
<option value="1_0_0_19931">Building Permit Statistics 112126 </option></select>"""


def report(*rows):
    return "\n".join((HEADER, *("  ".join(row) for row in rows), f"Total Permits  {len(rows)}"))


def row(number, use, work, project, issued="11/23/2026"):
    return (number, use, work, issued, "10 TEST ROAD, BILLINGS, MT", "PRIVATE OWNER", "BUILDER LLC", project, "$150,000")


class BillingsWeeklyTests(unittest.TestCase):
    def test_wrapped_building_use_requires_known_columns_and_totals(self):
        header = HEADER.replace("Building Use  Application Type", "Building  Permit Application")
        header = header.replace("Permit Address", "Permit_Address") + "\n                 Use"
        permit = row("PR2602546", "MUL", NEW_APARTMENTS, "LB Lofts Apartments", "12/11/2026")
        text = report(permit).replace(HEADER, header)
        period = date(2026, 12, 12)
        parsed = parse_report(text, period)["PR2602546"]
        self.assertEqual(parsed["classification"], "MULTIFAMILY")
        self.assertEqual(parsed["issued"], "2026-12-11")
        self.assertEqual(parsed["contractor"], "BUILDER LLC")
        for old, new in (("Use", "Unit"), ("Date Issued", "Date Applied"),
                         ("Owner Name  Contractor Name", "Contractor Name  Owner Name"),
                         ("Total Permits  1", "Total Permits  2")):
            with self.subTest(old=old), self.assertRaises(RuntimeError):
                parse_report(text.replace(old, new), period)

    def test_intermediate_week_gap_and_unverified_index_fail(self):
        start = date(2026, 11, 1)
        self.assertEqual(archive_reports(ARCHIVE, start, WEEK),
                         [(date(2026, 11, 21), "19931"), (WEEK, "19940")])
        with self.assertRaisesRegex(RuntimeError, "missing intermediate"):
            archive_reports(ARCHIVE.replace("112126", "111526"), start, WEEK)
        with self.assertRaisesRegex(RuntimeError, "category is missing"):
            archive_reports("unrelated site", start, WEEK)

    def test_both_number_shapes_and_explicit_new_scope(self):
        text = report(
            row("PR2600346", "MUL", NEW_APARTMENTS, "North Park Apartments Building 1"),
            row("PR2600349", "COM", "New Commercial", "North Park Apartments Building 4"),
            row("PR2603991", "COM", "New Commercial", "New warehouse"),
            row("PR2603992", "COM", "New Commercial", "New warehouse interior alteration"),
            row("BP-24-03389", "COM", "Addition", "New warehouse addition"),
            row("PR2603717", "RES", NEW_HOMES, "SFR"),
        )
        parsed = parse_report(text, WEEK)
        self.assertEqual(list(parsed), [
            "PR2600346", "PR2600349", "PR2603991", "PR2603992", "BP-24-03389", "PR2603717",
        ])
        self.assertEqual([item["classification"] for item in parsed.values()],
                         ["MULTIFAMILY", None, "COMMERCIAL", None, None, "SINGLE_FAMILY"])
        self.assertNotIn("PRIVATE OWNER", str(parsed))
        with self.assertRaisesRegex(RuntimeError, "count disagrees"):
            parse_report(text.replace("Total Permits  6", "Total Permits  7"), WEEK)
        with self.assertRaisesRegex(RuntimeError, "malformed"):
            parse_report(text.replace("BP-24-03389", "BP-24-XYZ"), WEEK)

    @patch("billings_weekly.pdf_text")
    def test_source_coverage_is_separate_from_qualified_dates(self, pdf_text):
        request = Mock(side_effect=[BytesIO(ARCHIVE.encode()), BytesIO(b"first"), BytesIO(b"second")])
        pdf_text.side_effect = [
            report(row("PR2603717", "RES", NEW_HOMES, "SFR", issued="11/20/2026")),
            report(
                row("PR2600346", "MUL", NEW_APARTMENTS, "North Park Apartments Building 1"),
                row("PR2603993", "RES", "Solar", "Rooftop photovoltaic", issued="11/25/2026"),
            ),
        ]
        coverage = {}
        records = read_reports(
            {"source_url": "https://www.billingsmt.gov/Archive.aspx"},
            date(2026, 11, 1), date(2026, 12, 5), request, coverage,
        )
        self.assertEqual([raw["number"] for raw, _ in records], ["PR2603717", "PR2600346"])
        self.assertEqual(records[1][1], "https://www.billingsmt.gov/Archive/ViewFile/Item/19940")
        self.assertEqual(coverage, {
            "start": date(2026, 11, 20), "latest": date(2026, 11, 25), "end": WEEK,
        })

    def test_source_failure_preserves_the_latest_report_date_and_eligible_date(self):
        config = {
            "state": "MT", "issuer": "Billings", "adapter": "billings_weekly_pdf",
            "attribution": "City of Billings", "source_url": "https://www.billingsmt.gov/Archive.aspx",
            "scope": "Billings weekly issued permits",
        }
        rows = {"MT:BILLINGS:PR2600346": {"issue_date": "2026-11-23"}}
        report_coverage = {"start": date(2026, 11, 4), "end": WEEK, "latest": date(2026, 11, 25)}
        start, end = date(2026, 11, 3), date(2026, 12, 7)
        first, second = "2026-12-07T14:37:00+00:00", "2026-12-07T22:37:00+00:00"
        success = make_health(config, {}, rows, rows, start, end, first, None, report_coverage)
        failure = make_health(config, success, rows, {}, start, end, second, "PDF unavailable")
        self.assertEqual(success["latest_official_record_date"], "2026-11-25")
        self.assertEqual(success["latest_collected_record_date"], "2026-11-23")
        self.assertEqual(failure["latest_official_record_date"], "2026-11-25")
        self.assertEqual(failure["latest_collected_record_date"], "2026-11-23")
        self.assertEqual(failure["coverage_end"], "2026-11-28")
        self.assertEqual(failure["last_successful_refresh"], first)
        self.assertEqual(failure["last_attempt_at"], second)
        self.assertEqual(failure["retained_count"], 1)
