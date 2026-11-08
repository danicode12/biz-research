import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import govdata
import merge

QCEW = ('"area_fips","own_code","industry_code","qtrly_estabs","month3_emplvl","total_qtrly_wages","avg_wkly_wage"\n'
        '"72000","5","561710",92,387,2255813,455\n"72000","1","561710",0,0,0,0\n')
CBP = '[["ESTAB","EMP","PAYANN","NAICS2017_LABEL","NAICS2017","state"],\n["90","633","15417","Exterminating and pest control services","561710","72"]]'


class ParseTest(unittest.TestCase):
    def test_parse_qcew(self):
        self.assertEqual(govdata.parse_qcew(QCEW)["qtrly_estabs"], "92")

    def test_parse_cbp_and_bad_key(self):
        self.assertEqual(govdata.parse_cbp(CBP)["EMP"], "633")
        with self.assertRaises(govdata.DataError):
            govdata.parse_cbp("<html>missing_key</html>")

    def test_cbp_naics_variable_by_year(self):
        for y in (2012, 2016):
            u = govdata.cbp_url(y, "561710", with_key=False)
            self.assertIn("NAICS2012", u)
            self.assertNotIn("NAICS2017", u)
        for y in (2017, 2022):
            u = govdata.cbp_url(y, "561710", with_key=False)
            self.assertIn("NAICS2017", u)
            self.assertNotIn("NAICS2012", u)

    def test_pull_cbp_2012_uses_naics2012_label(self):
        body = CBP.replace("NAICS2017", "NAICS2012")
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "run"
            with mock.patch.object(govdata, "_get", return_value=body):
                govdata.pull(run, "d03", "cbp", year=2012, naics="561710")
            self.assertIn("Exterminating and pest control services", (run / "evidence" / "d03.jsonl").read_text())

    def test_cbp_suppressed_zero_is_not_a_found_row(self):
        body = ('[["ESTAB","EMP","PAYANN","NAICS2012_LABEL","NAICS2012","state"],\n'
                '["78","0","0","Exterminating and pest control services","561710","72"]]')
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "run"
            with mock.patch.object(govdata, "_get", return_value=body):
                ids = govdata.pull(run, "d04", "cbp", year=2012, naics="561710", item="K03")
            self.assertEqual(len(ids), 3)
            rows = [json.loads(l) for l in (run / "evidence" / "d04.jsonl").read_text().splitlines()]
            found = [r for r in rows if r["state"] == "found"]
            self.assertEqual([r["value"] for r in found], ["78"])
            missing = [r for r in rows if r["state"] == "not_found"]
            self.assertEqual(len(missing), 2)
            self.assertTrue(all("suppressed" in r["note"] and r["searches"] for r in missing))

    def test_qcew_suppressed_zero_is_not_a_found_row(self):
        body = ('"area_fips","own_code","industry_code","agglvl_code","size_code","year","qtr","disclosure_code",'
                '"qtrly_estabs","month1_emplvl","month2_emplvl","month3_emplvl","total_qtrly_wages","avg_wkly_wage"\n'
                '"72000","5","561710","58","0","2025","1","N",5,0,0,0,0,0\n')
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "run"
            with mock.patch.object(govdata, "_get", return_value=body):
                govdata.pull(run, "d05", "qcew", year=2025, qtr=1, industry="561710", item="K03")
            rows = [json.loads(l) for l in (run / "evidence" / "d05.jsonl").read_text().splitlines()]
            self.assertEqual([r["value"] for r in rows if r["state"] == "found"], ["5"])
            missing = [r for r in rows if r["state"] == "not_found"]
            self.assertEqual(len(missing), 3)
            self.assertTrue(all("disclosure_code N" in r["note"] and r["searches"] for r in missing))

    def test_public_urls_have_no_keys(self):
        self.assertNotIn("key=", govdata.cbp_url(2022, "561710", "72", with_key=False))
        self.assertNotIn("api_key", govdata.fred_url("PRUR", with_key=False))

    def test_pull_qcew_writes_rows_that_pass_quote_check(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "run"
            with mock.patch.object(govdata, "_get", return_value=QCEW):
                ids = govdata.pull(run, "d01", "qcew", year=2025, qtr=1, industry="561710", item="K01")
            self.assertEqual(ids, ["d01-001", "d01-002", "d01-003", "d01-004"])
            (run / "verification").mkdir()
            s = merge.merge(run)
            self.assertEqual((s["quote_ok"], s["rejects"]), (4, 0))
            claims = (run / "ledger.csv").read_text()
            self.assertIn("Average weekly wage", claims)
            self.assertIn("Total quarterly wages", claims)

    def test_pull_cbp_keeps_key_out_of_ledger(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "run"
            with mock.patch.object(govdata, "_get", return_value=CBP):
                govdata.pull(run, "d02", "cbp", year=2022, naics="561710")
            text = (run / "evidence" / "d02.jsonl").read_text() + (run / "sources" / "index.jsonl").read_text()
            self.assertNotIn("key=", text)


@unittest.skipUnless(os.environ.get("BIZR_NET") == "1", "network test; set BIZR_NET=1")
class LiveTest(unittest.TestCase):
    def test_known_answers(self):
        self.assertEqual(govdata.selftest(), [])


if __name__ == "__main__":
    unittest.main()
