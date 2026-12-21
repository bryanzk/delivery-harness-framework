from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from _support import ROOT, SCRIPTS, run

sys.path.insert(0, str(SCRIPTS))
import check_site  # noqa: E402
import import_site  # noqa: E402

PAGE = '<!doctype html><html lang="en"><head><title>{title}</title></head><body>{body}</body></html>'


def write_site(root: Path, pages: dict[str, str], cname: str = "deliveryharness.com") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for name, body in pages.items():
        (root / name).write_text(PAGE.format(title=name, body=body), encoding="utf-8")
    (root / "CNAME").write_text(cname + "\n", encoding="utf-8")
    return root


class SiteCheckTest(unittest.TestCase):
    def test_published_site_passes(self):
        """A failure names the page and the broken link or missing field: fix it in site/."""
        code, out, err = run([sys.executable, str(SCRIPTS / "check_site.py")])
        self.assertEqual(code, 0, out or err)

    def test_reports_a_missing_link_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = write_site(Path(tmp), {"index.html": '<a href="./gone.html#x">x</a><a href="./">home</a>'})
            self.assertEqual(check_site.check(site), ["index.html: link to a missing file: ./gone.html#x"])

    def test_ignores_external_links_and_query_strings(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = write_site(Path(tmp), {"index.html": '<a href="https://example.com/a">a</a>'
                                                        '<link href="./s.css?v=3">'})
            (site / "s.css").write_text("", encoding="utf-8")
            self.assertEqual(check_site.check(site), [])

    def test_reports_a_link_outside_the_site(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = write_site(Path(tmp) / "site", {"index.html": '<a href="../secret.html">x</a>'})
            (Path(tmp) / "secret.html").write_text("x", encoding="utf-8")
            self.assertEqual(check_site.check(site), ["index.html: link to a missing file: ../secret.html"])

    def test_reports_pages_that_disagree_on_the_status_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = write_site(Path(tmp), {"a.html": '<p data-dhf-status="2026-12-03"></p>',
                                          "index.html": '<p data-dhf-status="2026-12-09"></p>'})
            problems = check_site.check(site)
            self.assertEqual(len(problems), 1)
            self.assertIn("disagree on data-dhf-status", problems[0])

    def test_reports_a_wrong_cname_and_missing_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = write_site(Path(tmp), {"index.html": ""}, cname="example.com")
            (site / "index.html").write_text('<html lang="en"><body></body></html>', encoding="utf-8")
            self.assertEqual(check_site.check(site), ["index.html: no <title>",
                                                      "CNAME must contain deliveryharness.com"])


class SiteBuildTest(unittest.TestCase):
    def test_generated_pages_are_current(self):
        """A failure names the page: run python3 scripts/build_site.py and commit the result."""
        code, out, err = run([sys.executable, str(SCRIPTS / "build_site.py"), "--check"])
        self.assertEqual(code, 0, out or err)

    def test_status_text_comes_from_the_conformance_table(self):
        import site_status
        status = site_status.load()
        index = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
        self.assertIn(f'data-dhf-status="{status["latest"]}"', index)
        table = site_status.host_table(status, "en")
        self.assertEqual(table.count("<tr>"), 1 + len(site_status.HOSTS))
        self.assertIn("all seven functions", site_status.host_summary(status, "en"))

    def test_unknown_placeholder_is_an_error(self):
        import site_status
        with self.assertRaises(site_status.StatusError):
            site_status.fill("{{status:nope}}", site_status.load(), "en", "p")

    def test_reports_an_internal_tracker_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = write_site(Path(tmp), {"index.html": "<p>see SHI-123</p>"})
            self.assertEqual(check_site.check(site), ["index.html: internal tracker id SHI-123"])


class SiteImportTest(unittest.TestCase):
    def make_source(self, root: Path) -> Path:
        docs = root / "docs"
        docs.mkdir(parents=True)
        (docs / "index.html").write_text('<a href="./notes.md#top">n</a><a href="./a.html">a</a>', encoding="utf-8")
        (docs / "a.html").write_text("a", encoding="utf-8")
        (docs / "case.html").write_text("c", encoding="utf-8")
        (docs / "notes.md").write_text("n", encoding="utf-8")
        (docs / "s.css").write_text("css", encoding="utf-8")
        (docs / "CNAME").write_text("deliveryharness.com\n", encoding="utf-8")
        for cmd in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@example.com",
                                                    "commit", "-q", "-m", "x"]):
            subprocess.run(["git", "-C", str(root), *cmd], check=True, capture_output=True)
        return root

    def test_copies_pages_and_assets_and_points_markdown_links_at_the_source_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = self.make_source(Path(tmp))
            commit = import_site.source_commit(source)
            files = import_site.planned(source, {"case.html"})
            self.assertEqual(sorted(files), ["CNAME", "IMPORTED_FROM.json", "a.html", "index.html", "s.css"])
            self.assertIn(f'href="https://github.com/bryanzk/MyCodexEnv/blob/{commit}/docs/notes.md#top"',
                          files["index.html"].decode())
            self.assertIn('href="./a.html"', files["index.html"].decode())

    def test_points_case_links_at_neutral_aliases_and_replaces_names(self):
        q = "Ship" + "Q"
        page = (f'<a href="./{q.lower()}-dhf-safe-controlled-recovery-en.html#step">r</a>'
                f'<p>06 · {q} rollback</p><footer>Published by {"Ship" + "AI"}.ca</footer>')
        out = import_site.neutralize("p.html", page)
        self.assertIn(f'href="{import_site.CASES_BASE}case-controlled-recovery-en.html#step"', out)
        self.assertIn("06 · Freight-quote rollback", out)
        self.assertIn("Public DHF reference", out)

    def test_stops_when_a_forbidden_name_is_left(self):
        with self.assertRaises(import_site.ImportError_):
            import_site.neutralize("p.html", "<p>" + "Ship" + "Q" + " is new</p>")

    def test_rejects_an_exclusion_that_names_no_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = self.make_source(Path(tmp))
            with self.assertRaises(import_site.ImportError_):
                import_site.planned(source, {"missing.html"})


if __name__ == "__main__":
    unittest.main()
