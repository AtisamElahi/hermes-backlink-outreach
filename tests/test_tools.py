"""Tests for the parts of Hermes that must never get wrong: contact parsing and the send safety rails.
Run: python3 -m unittest discover tests"""
import contextlib, io, sys, tempfile, unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import find_contacts as fc  # noqa: E402
import send_outreach as so  # noqa: E402


class ContactParsing(unittest.TestCase):
    def test_mailto_and_plain_text(self):
        page = '<a href="mailto:Editor@Site.example?subject=hi">x</a> or info@site.example.'
        self.assertEqual(fc.emails_in(page), {"editor@site.example", "info@site.example"})

    def test_obfuscated_at_dot(self):
        self.assertIn("jane@blog.example", fc.emails_in("jane [at] blog [dot] example"))

    def test_html_entities(self):
        self.assertIn("news@paper.example", fc.emails_in("news&#64;paper&#46;example"))

    def test_cloudflare_cfemail(self):
        key, addr = 0x42, "hello@site.example"
        hexstr = f"{key:02x}" + "".join(f"{ord(c) ^ key:02x}" for c in addr)
        self.assertEqual(fc.decode_cfemail(hexstr), addr)
        self.assertIn(addr, fc.emails_in(f'<span data-cfemail="{hexstr}">[email protected]</span>'))

    def test_junk_and_noreply_dropped(self):
        found = fc.emails_in("logo@2x.png noreply@site.example x@sentry.io")
        self.assertEqual(found, set())

    def test_rank_prefers_same_domain_editor_over_sales(self):
        emails = ["sales@site.example", "editor@site.example", "someone@gmail.com"]
        self.assertEqual(sorted(emails, key=lambda e: fc.rank(e, "site.example"))[0], "editor@site.example")


class SendSafetyRails(unittest.TestCase):
    """Dry run against a temp ledger: only clean APPROVED rows may be queued."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        so.HOME = Path(self.tmp.name)
        self.client = "client.example"
        d = so.HOME / "clients" / self.client
        d.mkdir(parents=True)
        (d / "suppression.txt").write_text("blocked@a.example\n")
        old = (datetime.now() - timedelta(days=10)).isoformat(timespec="seconds")
        base = dict(subject="Hi", body="Body", followup1="F1", followup2="F2")
        self.rows = [
            dict(base, id="T-1", site="ok.example", email="ed@ok.example", email_verdict="safe", status="APPROVED"),
            dict(base, id="T-2", site="a.example", email="blocked@a.example", email_verdict="safe", status="APPROVED"),
            dict(base, id="T-3", site="b.example", email="x@b.example", email_verdict="invalid", status="APPROVED"),
            dict(base, id="T-4", site="c.example", email="y@c.example", email_verdict="safe", status="DRAFT"),
            dict(base, id="T-5", site="shared.example", email="z@shared.example", email_verdict="safe", status="APPROVED"),
            dict(base, id="T-6", site="f.example", email="f@f.example", email_verdict="safe", status="SENT",
                 sent_at=old, last_sent_at=old, followups_sent="0"),
        ]
        so.write_rows(d / "outreach.csv", self.rows)
        other = so.HOME / "clients" / "other.example"
        other.mkdir()
        so.write_rows(other / "outreach.csv", [dict(id="O-1", site="shared.example", email="z@shared.example",
                                                    status="SENT", sent_at=datetime.now().isoformat())])

    def tearDown(self):
        self.tmp.cleanup()

    def run_dry(self):
        out = io.StringIO()
        sys.argv = ["send_outreach.py", self.client]
        with contextlib.redirect_stdout(out):
            so.main()
        rows = {r["id"]: r for r in so.read_rows(so.HOME / "clients" / self.client / "outreach.csv")}
        return out.getvalue(), rows

    def test_dry_run_sends_nothing_and_filters(self):
        out, rows = self.run_dry()
        self.assertIn("DRY RUN", out)
        self.assertIn("would send FIRST T-1", out)       # clean approved row
        self.assertIn("would send FUP1  T-6", out)       # follow-up due after 5 days
        self.assertNotIn("T-4", out)                     # drafts never go out
        self.assertEqual(rows["T-2"]["status"], "SKIP")  # suppressed address
        self.assertEqual(rows["T-3"]["status"], "SKIP")  # invalid email
        self.assertEqual(rows["T-5"]["status"], "SKIP")  # site pitched for another client <90 days
        self.assertEqual(rows["T-1"]["status"], "APPROVED")  # dry run changes no sent state
        self.assertFalse((so.HOME / "logs").exists())


if __name__ == "__main__":
    unittest.main()
