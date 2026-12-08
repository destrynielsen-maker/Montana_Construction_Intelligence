from datetime import date
import unittest

from great_falls_monthly import parse_month


FIRST = date(2026, 11, 1)
LAST = date(2026, 11, 30)
URL = "https://greatfallsmt.gov/DocumentCenter/View/15007/2026-Current-Permit-Valuations"
CONTROL = """Building (Residential) B-Single Family New
BLDR-01018877-2026 11/18/2026 Contractor:
EXAMPLE BUILDER LLC
4605 11TH ST NE
GREAT FALLS, MT 59404
Total: $6,232.95
Paid: $6,232.95
Due: $0.00
single family, stick framed, residence with an
attached garageValue: $490,000.00
Square Footage: 1,989.00
BLDR-01018589-2026 11/19/2026 Owner:
EXAMPLE PROPERTY OWNER
4610 11TH ST NE
GREAT FALLS, MT 59404
Total: $2,196.45
Paid: $2,196.45
Due: $0.00
SMALL HOUSE (ADU) ON SOUTH SIDE OF
PROPERTYValue: $100,000.00
Square Footage: 0.00
"""


class GreatFallsMonthlyTests(unittest.TestCase):
    def test_reconciles_all_issued_ids_without_reporting_accessory_buildings(self):
        seen, items = parse_month([(1, 1, 305, LAST, CONTROL)], FIRST, URL)
        self.assertEqual(seen, {"BLDR-01018877-2026", "BLDR-01018589-2026"})
        self.assertEqual(len(items), 1)
        permit, evidence = items[0]
        self.assertEqual(permit["number"], "BLDR-01018877-2026")
        self.assertEqual(permit["issued"], "2026-11-18")
        self.assertEqual(permit["classification"], "SINGLE_FAMILY")
        self.assertEqual(permit["contractor"], "EXAMPLE BUILDER LLC")
        self.assertEqual(evidence, URL + "#page=305")

    def test_missing_page_and_repeated_ids_fail_closed(self):
        with self.assertRaisesRegex(RuntimeError, "pages did not reconcile"):
            parse_month([(1, 2, 305, LAST, CONTROL)], FIRST, URL)
        with self.assertRaisesRegex(RuntimeError, "permit IDs or issue dates"):
            parse_month([(1, 2, 305, LAST, CONTROL), (2, 2, 306, LAST, CONTROL)], FIRST, URL)
