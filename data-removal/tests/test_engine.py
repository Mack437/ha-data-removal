import os, sys, tempfile, unittest
from datetime import date, timedelta
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import engine, import_tracker

IDENT = {"full_name": "Test Person", "email": "test@example.com",
         "city": "Exampletown", "state": "MN", "zip": "00000",
         "date_of_birth": "1990-01-01"}  # fixture only, not a real person
BROKER = {"domain": "example-broker.com", "name": "Example Broker",
          "emails": '["privacy@example-broker.com"]', "method": "email"}

class TestLetter(unittest.TestCase):
    def test_mn_law_and_no_dob_by_default(self):
        l = engine.build_letter(IDENT, BROKER)
        self.assertIn("325M.14", l); self.assertIn("45 days", l)
        self.assertNotIn("1990-01-01", l); self.assertNotIn("Date of birth", l)
    def test_dob_only_when_required(self):
        l = engine.build_letter(IDENT, BROKER, requires_dob=True)
        self.assertIn("1990-01-01", l)
    def test_no_ssn(self):
        self.assertNotIn("social security", engine.build_letter(IDENT, BROKER).lower())

class TestRegistry(unittest.TestCase):
    def test_dedupe(self):
        out = engine.dedupe([
            {"domain": "A.com", "name": "A", "emails": ["a@a.com"]},
            {"domain": "a.com", "name": "A", "emails": ["b@a.com"],
             "opt_out_url": "https://a.com/optout"}])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["emails"], ["a@a.com", "b@a.com"])
        self.assertEqual(out[0]["method"], "form")
    def test_shipped_registry(self):
        reg = engine.load_registry()
        self.assertGreater(len(reg), 1000)
        self.assertEqual(len(reg), len({b["domain"] for b in reg}))

class TestClocks(unittest.TestCase):
    def test_deadline(self):
        self.assertEqual(engine.deadline(date(2026, 12, 1)), date(2027, 1, 15))
    def test_clock_states(self):
        self.assertEqual(engine.clock_state(date(2026, 1, 1), date(2026, 1, 10)), "within_window")
        self.assertEqual(engine.clock_state(date(2026, 1, 1), date(2026, 2, 10)), "due_soon")
        self.assertEqual(engine.clock_state(date(2026, 1, 1), date(2026, 3, 1)), "overdue")

class TestClassifier(unittest.TestCase):
    def test_classes(self):
        cases = {
            "We have deleted your data from our systems": "confirmed_gone",
            "Please click the link to confirm your request": "confirm_click",
            "Please complete the captcha": "captcha",
            "Upload a government ID to continue": "needs_id",
            "We need your date of birth": "needs_dob",
            "Certify under penalty of perjury": "attestation",
            "We cannot delete this; we are exempt": "refused",
            "We received your request, case number 123": "acknowledged",
            "Submit through our privacy portal only": "portal_only",
            "Undeliverable: mailbox not found": "bounce",
            "Hello there": "other",
        }
        for text, want in cases.items():
            self.assertEqual(engine.classify_reply(text), want, text)

class TestLinks(unittest.TestCase):
    def test_verify(self):
        self.assertTrue(engine.verify_confirm_link("https://spokeo.com/confirm/x", "spokeo.com"))
        self.assertTrue(engine.verify_confirm_link("https://www.spokeo.com/c", "spokeo.com"))
        self.assertFalse(engine.verify_confirm_link("https://evil.com/c", "spokeo.com"))
        self.assertFalse(engine.verify_confirm_link("https://bit.ly/x", "spokeo.com"))
        self.assertFalse(engine.verify_confirm_link("https://spokeo.com.evil.com/c", "spokeo.com"))

class TestStoreQueue(unittest.TestCase):
    def test_queue_and_batch(self):
        with tempfile.TemporaryDirectory() as d:
            s = engine.Store(d)
            s.seed(engine.dedupe([dict(BROKER, emails=["privacy@example-broker.com"])]))
            self.assertEqual(len(s.next_batch(15)), 1)
            s.add_waiting("example-broker.com", "captcha", "manual")
            self.assertEqual(len(s.waiting()), 1)
            self.assertEqual(s.counts().get("waiting_on_you"), 1)
            s.mark_sent("example-broker.com", today=date(2026, 1, 1))
            self.assertEqual(len(s.overdue(date(2026, 3, 1))), 1)
    def test_dry_run_sends_nothing(self):
        result, body = engine.send_letter({"dry_run": True}, IDENT, BROKER)
        self.assertEqual(result, "dry-run"); self.assertIn("Example Broker", body)

class TestImport(unittest.TestCase):
    def test_status_map(self):
        self.assertEqual(import_tracker.map_status("Confirmed gone"), "confirmed_gone")
        self.assertEqual(import_tracker.map_status("waiting confirm click"), "waiting_on_you")
        self.assertIsNone(import_tracker.map_status("???"))

if __name__ == "__main__":
    unittest.main()
