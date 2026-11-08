import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import domains


class DomainsTest(unittest.TestCase):
    def test_collapsed(self):
        urls = [f"https://www.rentokil.com/pr/p{i}" for i in range(6)] + [f"https://site{i}.com" for i in range(4)]
        r = domains.collapse(urls)
        self.assertEqual((r["top_domain"], r["top_share"], r["collapsed"]), ("rentokil.com", 0.6, True))

    def test_diverse(self):
        r = domains.collapse([f"https://site{i}.com/x" for i in range(10)])
        self.assertFalse(r["collapsed"])

    def test_empty_counts_as_collapsed(self):
        self.assertTrue(domains.collapse([])["collapsed"])


if __name__ == "__main__":
    unittest.main()
