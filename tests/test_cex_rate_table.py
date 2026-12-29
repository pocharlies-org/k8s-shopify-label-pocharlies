"""The CEX rate table ConfigMap is the generator's output, one quote per product (SKIRM-424);
from 2027-01-01 00:00 Europe/Madrid every row carries the +4.5 % increase (SKIRM-1024)."""
import json
import subprocess
import sys
import unittest
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VALID_FROM_2027 = "2027-01-01T00:00:00+01:00"
UPLIFT_2027 = Decimal("1.045")


def configmap_rows() -> list:
    doc = (ROOT / "k8s/cex-config.yaml").read_text().split("\n---\n")[0]
    block = doc.split("  rate-table.json: |\n", 1)[1]
    return json.loads("\n".join(line[4:] for line in block.splitlines()))


def generator_rows() -> list:
    out = subprocess.run(
        [sys.executable, "-I", str(ROOT / "scripts/generate-cex-rate-table.py")],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return json.loads(out)


def row_key(row: dict) -> tuple:
    return (
        row.get("contractScope", "direct"),
        row.get("currency", "EUR"),
        row["service"],
        row.get("zone", "any"),
        row["maxWeightKg"],
    )


def uplift(amount: str) -> str:
    return str((Decimal(amount) * UPLIFT_2027).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


class CexRateTableTest(unittest.TestCase):
    def test_configmap_and_json_match_generator(self):
        rows = generator_rows()
        self.assertEqual(configmap_rows(), rows)
        self.assertEqual(json.loads((ROOT / "scripts/cex-rate-table.json").read_text()), rows)

    def test_no_paq_ecommerce_rows(self):
        # Labels ships "Paq Ecommerce" as product 93 = ePaq 24; its rows only duplicated ePaq24.
        services = {row["service"] for row in configmap_rows()}
        self.assertNotIn("PaqEcommerce", services)

    def test_epaq24_peninsula_is_contract_rate(self):
        rows = [
            r for r in configmap_rows()
            if r["service"] == "EPAQ24"
            and r["zone"] == "peninsula"
            and r["maxWeightKg"] == 2
            and "validFrom" not in r
        ]
        self.assertEqual([r["totalCharges"] for r in rows], ["4.24"])

    def test_2027_rows_cover_the_whole_table_with_the_uplift(self):
        rows = configmap_rows()
        for row in rows:
            self.assertIn(row.get("validFrom"), (None, VALID_FROM_2027))
        base_rows = [r for r in rows if "validFrom" not in r]
        dated_rows = [r for r in rows if "validFrom" in r]
        base = {row_key(r): r for r in base_rows}
        dated = {row_key(r): r for r in dated_rows}
        self.assertEqual(len(base), len(base_rows), "one row per service, zone and bracket")
        self.assertEqual(len(dated), len(dated_rows), "one dated row per service, zone and bracket")
        self.assertEqual(len(base), len(dated), "every bracket has its 2027 row")
        self.assertEqual(set(dated), set(base))
        for key, old in base.items():
            new = dated[key]
            self.assertEqual(new["totalCharges"], uplift(old["totalCharges"]), key)
            if "additionalKgCharge" in old:
                self.assertEqual(
                    new["additionalKgCharge"], uplift(old["additionalKgCharge"]), key
                )
            for field in ("baseWeightKg", "currency", "transitDays"):
                self.assertEqual(new.get(field), old.get(field), key)

    def test_valid_from_is_madrid_midnight(self):
        self.assertEqual(
            datetime.fromisoformat(VALID_FROM_2027),
            datetime(2026, 12, 31, 23, 0, tzinfo=timezone.utc),
        )
        for row in configmap_rows():
            if "validFrom" in row:
                self.assertEqual(row["validFrom"], VALID_FROM_2027)


if __name__ == "__main__":
    unittest.main()
