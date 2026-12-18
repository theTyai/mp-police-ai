"""Regression tests for the failures found in the 18 December 2026 review. No database or model is needed."""
import unittest
from datetime import date
from unittest import mock

from backend import audit, security
from backend.ai import answer, validator
from backend.http_files import attachment
from backend.retrieval import hybrid_search, records
from backend.retrieval.filters import Filters, extract_filters
from backend.retrieval.query_router import chat_kind, refers_back, retrieval_query, understand
from backend.security import CurrentUser
from common import config, llm
from preprocessing.chunking import chunk_sections
from preprocessing.extractors import Section

VOCAB = {"districts": ["Bhopal", "Sehore", "Indore", "Ujjain", "Dhar"], "offences": ["Burglary", "UPI fraud"],
         "stations": ["PS Bhopal Kotwali", "Vijay Nagar"], "name_words": {"rahul", "sharma", "sagar", "verma"}}
ANCHOR = date(2025, 11, 16)
USER = CurrentUser(1, "dept1", "Officer", "department_user", ["D01"])


def ask(q, history=None):
    r = understand(q, history or [], VOCAB, ANCHOR)
    return r["intent"], r["filters"]


class NothingIsSilentlyIgnored(unittest.TestCase):
    def test_person(self):
        for q in ("Rahul Sharma ke kitne cases hain?", "how many cases does rahul sharma have", "राहुल शर्मा के कितने मामले हैं?"):
            intent, f = ask(q)
            self.assertEqual((intent, f.person), ("count", ["rahul", "sharma"]), q)

    def test_unknown_person_is_still_a_filter(self):
        self.assertEqual(ask("Rakesh Mehra ke kitne cases hain")[1].person, ["rakesh", "mehra"])

    def test_first_name_that_is_also_a_district(self):
        f = ask("Sagar Verma ke cases dikhao")[1]
        self.assertEqual((f.person, f.districts), (["sagar", "verma"], []))
        self.assertEqual(ask("Sagar mein kitne cases hain")[1].districts, ["Sagar"])

    def test_police_station(self):
        self.assertEqual(ask("Kotwali thana mein kitne cases hain?")[1].station, "kotwali")
        self.assertEqual(ask("Vijay Nagar thane ke pending cases")[1].station, "vijay nagar")

    def test_amount(self):
        self.assertEqual(ask("How many UPI fraud cases above 5 lakh?")[1].amount_min, 500_000)
        self.assertEqual(ask("2 lakh se kam wale cases dikhao")[1].amount_max, 200_000)
        f = ask("fraud cases between 1 and 5 lakh")[1]
        self.assertEqual((f.amount_min, f.amount_max), (100_000, 500_000))
        self.assertFalse(ask("more than 5 cases in Bhopal")[1].has_amount())

    def test_not(self):
        for q in ("how many cases are not closed?", "kitne case band nahi hue"):
            f = ask(q)[1]
            self.assertEqual((f.status_label, f.not_status), ("closed", True), q)
        self.assertTrue(ask("Bhopal ke alawa kitne theft cases hain")[1].not_districts)
        self.assertFalse(ask("ye case pending hai ya nahi")[1].not_status)

    def test_unused_words_are_reported(self):
        self.assertIn("scooter", ask("How many cases involve a red scooter?")[1].ignored)
        for q in ("Mere department ke sabhi cases dikhao", "Kaun se cases abhi pending hain?",
                  "umm okey ye ujjain m huwe 10 fake kyc call k details bhejna jo last 2 mahine m huwe hai"):
            self.assertEqual(ask(q)[1].ignored, [], q)

    def test_filters_survive_the_browser(self):
        f = ask("Rahul Sharma cases not closed above 2 lakh in Kotwali thana")[1]
        self.assertEqual(Filters.from_dict(f.to_dict()).to_dict(), f.to_dict())


class RightKindOfAnswer(unittest.TestCase):
    def test_intents(self):
        for q, want in {"What is the punishment for theft?": "qa", "Who stole the jewellery in the burglary?": "qa",
                        "Draft a letter to the bank about the UPI fraud case": "draft", "hello": "chat",
                        "thank you": "chat", "Which district has more fraud, Indore or Bhopal?": "count",
                        "total amount lost in UPI fraud": "count", "cases between January and March 2025": "list"}.items():
            self.assertEqual(ask(q)[0], want, q)
        self.assertIsNone(chat_kind("hello, how many cases are pending"))

    def test_hindi_words_that_contain_a_district(self):
        self.assertEqual(extract_filters("धारा 379 क्या है?", VOCAB, ANCHOR).districts, [])
        self.assertEqual(extract_filters("आधार कार्ड से जुड़े मामले", VOCAB, ANCHOR).districts, [])
        self.assertEqual(extract_filters("धार में कितने मामले हैं", VOCAB, ANCHOR).districts, ["Dhar"])

    def test_old_topic_does_not_leak(self):
        h = [{"role": "user", "content": "FIR 145/2025 mein aaropi kaun hai?"}, {"role": "assistant", "content": "x"},
             {"role": "user", "content": "uska father kaun hai?"}, {"role": "assistant", "content": "y"}]
        self.assertNotIn("145/2025", retrieval_query("helmet rules kya hain?", h))
        self.assertIn("145/2025", retrieval_query("uski age kya hai?", h))        # two turns back
        self.assertTrue(refers_back("explain in detail"))


class Search(unittest.TestCase):
    def test_common_hindi_words_are_not_searched(self):
        self.assertEqual(hybrid_search.keyword_terms("भोपाल में चोरी के मामले के बारे में बताओ"), ["भोपाल", "चोरी"])

    def test_rows_are_never_cut_and_passages_name_their_document(self):
        rows = [f"FIR No: {i}/2025; Person: Name {i}; Status: Closed" for i in range(9)]
        chunks = chunk_sections([Section("\n".join(rows), "rows 2-10", whole=True)], "Register")
        self.assertEqual(len(chunks), 1)
        page = chunk_sections([Section("FIR 12/2025 opened.", "page 1", 1), Section("Recovery made.", "page 2", 2)], "Report")
        self.assertIn("[Document: Report | FIR 12/2025]", page[1]["content"])


class Prompt(unittest.TestCase):
    def test_prompt_always_fits(self):
        hit = {"doc_id": 1, "filename": "f.xlsx", "location": "rows", "department_id": "D01",
               "content": "FIR No: 1953/2023; Amount (Rs): 469000; राशि दर्ज है; " * 24}
        for ctx in (2048, 4096, 8192):
            with mock.patch.object(config, "LLM_NUM_CTX", ctx):
                msgs, used = answer.qa_messages("uska status?", [{"role": "user", "content": "x " * 900}] * 6, [hit] * 6, "en")
                self.assertTrue(used)
                self.assertLessEqual(sum(llm.estimate_tokens(m["content"]) for m in msgs), llm.prompt_budget() + 60)


class ClaimsAreChecked(unittest.TestCase):
    HITS = [{"doc_id": 1, "filename": "a.pdf", "location": "page 1", "department_id": "D01",
             "content": "The accused is Rahul Sharma, arrested on 21-03-2025. Loss: Rs 4,50,000. 60% recovered."}]

    def test_invented_facts_are_flagged(self):
        _, _, w = validator.validate("The accused is Mohan Lal [1]. He took Rs 9,00,000 [1].", self.HITS)
        self.assertIn("Mohan Lal", w[0])
        self.assertIn("9,00,000", w[0])

    def test_true_facts_are_not(self):
        for text in ("**Rahul Sharma** was arrested on 21 March 2025 [1].", "Loss was 4.5 lakh and 60% was recovered [1].",
                     "Aaropi Rahul Sharma hai, 450000 ka nuksan hua [1]."):
            self.assertEqual(validator.validate(text, self.HITS)[2], [], text)


class Security(unittest.TestCase):
    def test_csv_formulas_become_text(self):
        self.assertEqual(records.csv_safe('=HYPERLINK("x")'), "'=HYPERLINK(\"x\")")
        self.assertEqual(records.csv_safe("Rahul"), "Rahul")
        self.assertEqual(records.csv_safe(-5), -5)

    def test_download_header(self):
        for name in ("रिपोर्ट.pdf", 'a"b\r\nX: y.pdf'):
            value = attachment(name)["Content-Disposition"]
            value.encode("latin-1")
            self.assertNotIn("\n", value)

    def test_lockout_is_per_computer(self):
        security._failed.clear()
        for _ in range(5):
            security.record_failure("dept1", "10.0.0.9")
        self.assertTrue(security.is_locked("dept1", "10.0.0.9"))
        self.assertFalse(security.is_locked("dept1", "10.0.0.5"))
        security._failed.clear()

    def test_admin_does_not_see_questions(self):
        d = {"question": "secret", "cited": ["private.pdf"], "rows": 4}
        self.assertEqual(audit.visible_detail("admin", False, d), {"rows": 4})
        self.assertEqual(audit.visible_detail("principal", False, d), {"question": "secret", "rows": 4})

    def test_export_needs_the_audit_log(self):
        with mock.patch.object(audit, "user_conn", side_effect=RuntimeError("down")):
            audit.log(1, "x", "chat")                           # ordinary records do not stop an answer
            with self.assertRaises(Exception):
                audit.log(1, "x", "records_export", required=True)


if __name__ == "__main__":
    unittest.main()
