import pathlib, re, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]
class DemoTest(unittest.TestCase):
    def test_files_exist(self):
        self.assertTrue((ROOT/"index.html").exists())
        self.assertTrue((ROOT/"web"/"index.html").exists())
    def test_no_external_urls(self):
        for p in [ROOT/"index.html", ROOT/"web"/"index.html"]:
            text = p.read_text()
            self.assertIsNone(re.search(r"https?://", text), p)
            self.assertIsNone(re.search(r'(src|href)\s*=\s*["\']//', text), p)
    def test_label_and_redirect(self):
        self.assertIn("in-browser simulation", (ROOT/"web"/"index.html").read_text().lower())
        self.assertIn("web/", (ROOT/"index.html").read_text())
if __name__ == "__main__":
    unittest.main()
