from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse
import unittest

import collect


class KalispellTests(unittest.TestCase):
    config = collect.load_json(Path(__file__).parents[1] / "source.json", {})["additional_sources"][0]

    def test_issue_date_preserves_utc_encoded_civil_day(self):
        config = self.config
        issued = datetime(2026, 11, 24, tzinfo=timezone.utc)
        official = collect.official_date(int(issued.timestamp() * 1000), config, collect.source_timezone(config))
        self.assertEqual(official, date(2026, 11, 24))
        with self.assertRaisesRegex(ValueError, "UTC midnight"):
            collect.official_date(int(issued.replace(hour=4).timestamp() * 1000), config, collect.source_timezone(config))

    def test_padding_is_removed_from_identity_and_retained_in_public_lookup(self):
        config = self.config
        row = collect.normalize(config, config["source_url"], {
            "PermitNumber": "R26-203\r\n",
            "Address": "109 PEAKS VIEW LOOP",
            "BuildingUse": "Single Family Residence",
            "ProjectValue": 252400,
        }, date(2026, 11, 24))
        self.assertEqual(row["key"], "MT:KALISPELL:R26-203")
        self.assertEqual(row["permit_id"], "R26-203")
        self.assertEqual(parse_qs(urlparse(row["source_url"]).query)["where"], ["PermitNumber = 'R26-203\r\n'"])
