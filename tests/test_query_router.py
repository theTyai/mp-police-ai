"""Tests for question understanding: language, filters, time periods, follow-ups and intent.

Run:  python -m unittest discover -s tests -v      (or scripts\\run_tests.bat)
No database or model is needed.
"""
import unittest
from datetime import date

from backend.retrieval.filters import Filters, extract_filters
from backend.retrieval.periods import resolve_period
from backend.retrieval.query_router import detect_language, row_limit, understand

VOCAB = {"districts": ["Indore", "Ujjain", "Dewas", "Dhar"],
         "offences": ["Fake KYC call", "UPI fraud", "Fake job offer", "Sextortion", "SIM swap",
                      "Online shopping fraud"]}
ANCHOR = date(2025, 11, 16)


def ask(question, history=None):
    return understand(question, history or [], VOCAB, ANCHOR)


class Language(unittest.TestCase):
    def test_languages(self):
        self.assertEqual(detect_language("Show all cases in Indore"), "en")
        self.assertEqual(detect_language("Indore mein kitne cases hain?"), "hinglish")
        self.assertEqual(detect_language("इंदौर में कितने मामले हैं?"), "hi")
        self.assertEqual(detect_language("umm okey ye ujjain m huwe fake kyc call k details bhejna"), "hinglish")


class Filters_(unittest.TestCase):
    def test_screenshot_question(self):
        r = ask("umm okey ye ujjain m huwe 10 fake kyc call k details bhejna jo last 2 mahine m huwe hai")
        f = r["filters"]
        self.assertEqual(r["intent"], "list")
        self.assertEqual(f.districts, ["Ujjain"])
        self.assertEqual(f.offence_label, "Fake KYC call")
        self.assertEqual((f.date_from, f.date_to), ("2025-09-16", "2025-11-16"))

    def test_district_outside_scope_is_still_recognised(self):
        # Bhopal is not in this officer's data, but must still filter (and so return nothing), not be ignored
        self.assertEqual(ask("Bhopal mein kitne cases hai")["filters"].districts, ["Bhopal"])

    def test_hindi_district_and_period(self):
        f = ask("उज्जैन में पिछले 3 महीने की शिकायतें दिखाओ")["filters"]
        self.assertEqual(f.districts, ["Ujjain"])
        self.assertEqual(f.date_from, "2025-08-16")

    def test_vehicle_theft_synonym(self):
        f = extract_filters("gaadi chori ke kitne case hai Seoni mein", {}, ANCHOR)
        self.assertIn("%vehicle missing%", f.offence_patterns)

    def test_fir_is_not_a_year(self):
        f = extract_filters("FIR 145/2025 mein aaropi kaun hai?", VOCAB, ANCHOR)
        self.assertEqual(f.fir, "145/2025")
        self.assertIsNone(f.year)

    def test_may_the_verb_is_not_a_month(self):
        self.assertIsNone(extract_filters("which cases may be pending", VOCAB, ANCHOR).month)
        self.assertEqual(extract_filters("how many cases in may 2025", VOCAB, ANCHOR).month, 5)

    def test_export_filters_are_sanitised(self):
        f = Filters.from_dict({"districts": ["x" * 500], "year": "20; DROP TABLE", "date_from": "not-a-date",
                               "period": {"kind": "evil", "n": 9}})
        self.assertEqual(len(f.districts[0]), 60)
        self.assertIsNone(f.year)
        self.assertIsNone(f.date_from)
        self.assertIsNone(f.period)


class Periods(unittest.TestCase):
    def test_periods(self):
        a = date(2025, 11, 16)
        self.assertEqual(resolve_period({"kind": "last", "n": 2, "unit": "month"}, a), (date(2025, 9, 16), a))
        self.assertEqual(resolve_period({"kind": "prev", "n": 1, "unit": "month"}, a),
                         (date(2025, 10, 1), date(2025, 10, 31)))
        self.assertEqual(resolve_period({"kind": "this", "n": 1, "unit": "year"}, a), (date(2025, 1, 1), a))
        self.assertEqual(resolve_period({"kind": "last", "n": 1, "unit": "month"}, date(2025, 3, 31)),
                         (date(2025, 2, 28), date(2025, 3, 31)))

    def test_phrases(self):
        self.assertEqual(ask("pichhle mahine ke UPI fraud")["filters"].date_from, "2025-10-01")
        self.assertEqual(ask("is saal kitne sextortion case aaye")["filters"].date_from, "2025-01-01")
        self.assertEqual(ask("show cases since July 2025")["filters"].date_from, "2025-07-01")
        self.assertEqual(ask("last 30 days ke cases")["filters"].date_from, "2025-10-17")

    def test_row_limit(self):
        self.assertEqual(row_limit("show latest 10 cases"), 10)
        self.assertEqual(row_limit("last 2 months ke cases"), 25)   # a period, not a limit


class Intent(unittest.TestCase):
    def test_list_and_count(self):
        self.assertEqual(ask("Mere department ke sabhi cases dikhao")["intent"], "list")
        self.assertEqual(ask("Katni mein kitne vehicle missing cases hain?")["intent"], "count")
        self.assertEqual(ask("Dewas ke top 5 fraud cases")["intent"], "list")

    def test_document_questions(self):
        self.assertEqual(ask("FIR 145/2025 mein aaropi kaun hai?")["intent"], "qa")
        self.assertEqual(ask("cyber fraud complaint ka SOP kya hai?")["intent"], "qa")
        self.assertEqual(ask("What is the process for SIM swap complaints")["intent"], "qa")
        self.assertEqual(ask("hello kaise ho")["intent"], "chat")


class FollowUps(unittest.TestCase):
    def test_chain(self):
        history = []

        def turn(q):
            r = ask(q, history)
            history.extend([{"role": "user", "content": q},
                            {"role": "assistant", "content": "...", "filters": r["filters"].to_dict()}])
            return r

        turn("ujjain m huwe fake kyc call k details bhejna jo last 2 mahine m huwe hai")
        r = turn("bata do kaun kaun se complaints aaye hai")
        self.assertTrue(r["followup"])
        self.assertEqual(r["intent"], "list")
        self.assertEqual(r["filters"].districts, ["Ujjain"])
        self.assertEqual(r["filters"].offence_label, "Fake KYC call")
        r = turn("inme se pending kitne hai")
        self.assertEqual(r["intent"], "count")
        self.assertTrue(r["filters"].status_patterns)
        r = turn("aur Indore mein?")
        self.assertEqual(r["filters"].districts, ["Indore"])
        self.assertEqual(r["filters"].offence_label, "Fake KYC call")     # carried over through the chain
        r = turn("Mere department ke sabhi cases dikhao")
        self.assertFalse(r["followup"])                                    # "sabhi" starts fresh
        self.assertFalse(r["filters"].record_filters())


if __name__ == "__main__":
    unittest.main()
