"""Tests for the exact (no-LLM) answers to list and count questions."""
import unittest

from backend.ai import structured
from backend.retrieval.query_router import Filters

ROWS = [{"fir_no": "136/2025", "case_date": "03-09-2025", "police_station": "Vijay Nagar", "district": "Ujjain",
         "offence": "Fake KYC call", "person": "Sana Tiwari", "amount": 834000, "status": "Pending in court",
         "source": "document", "filename": "D02_case_register_00031.xlsx", "row_ref": "sheet 'Register' row 8"},
        {"fir_no": "1098/2025", "case_date": "21-09-2025", "police_station": "PS Ujjain Kotwali", "district": "Ujjain",
         "offence": "Fake KYC call", "person": None, "amount": None, "status": "Closed", "source": "database",
         "filename": None, "row_ref": None}]
BREAKDOWN = {"district": [{"label": "Ujjain", "cases": 2}], "offence": [{"label": "Fake KYC call", "cases": 2}],
             "status": [{"label": "Closed", "cases": 1}, {"label": "Pending in court", "cases": 1}],
             "year": [{"label": "2025", "cases": 2}]}


def filters(**kw):
    f = Filters()
    for k, v in kw.items():
        setattr(f, k, v)
    return f


class Build(unittest.TestCase):
    def test_list_has_table_badge_and_sources(self):
        text = structured.build("hinglish", "list", {"total": 2, "rows": ROWS, "breakdown": BREAKDOWN},
                                filters(districts=["Ujjain"], offence_patterns=["fake kyc call"],
                                        offence_label="Fake KYC call"))
        self.assertIn("**2 cases** mile [R]", text)
        self.assertIn("| FIR / ID |", text)
        self.assertIn("Rs 8,34,000", text)                 # Indian digit grouping
        self.assertIn("D02_case_register_00031.xlsx, row 8", text.replace("\u200b", ""))
        self.assertIn("Case database", text)

    def test_one_case_grammar(self):
        text = structured.build("hinglish", "list", {"total": 1, "rows": ROWS[:1], "breakdown": BREAKDOWN},
                                filters(districts=["Ujjain"]))
        self.assertIn("**1 case** mila", text)

    def test_nothing_in_period_shows_cases_without_the_period(self):
        asked = filters(districts=["Ujjain"], date_from="2025-10-21", date_to="2025-12-21",
                        period={"kind": "last", "n": 2, "unit": "month"}, anchored_on="2025-12-21")
        text = structured.build("en", "list", {"total": 2, "rows": ROWS, "breakdown": BREAKDOWN},
                                filters(districts=["Ujjain"]), asked=asked).replace("\u2011", "-")
        self.assertIn("No case records in your permitted scope match", text)
        self.assertIn("last 2 months, 21-10-2025 to 21-12-2025", text)
        self.assertIn("Without the time limit there are **2 such cases** [R]", text)
        self.assertIn("newest record date, 21-12-2025", text)

    def test_zero(self):
        text = structured.build("hi", "count", {"total": 0, "rows": [], "breakdown": {}, "relaxed": None},
                                filters(districts=["Bhopal"]))
        self.assertIn("कोई केस रिकॉर्ड नहीं मिला", text)

    def test_count_breakdown_skips_fixed_dimension(self):
        text = structured.build("en", "count", {"total": 2, "rows": [], "breakdown": BREAKDOWN},
                                filters(districts=["Ujjain"]))
        self.assertNotIn("**By district**", text)
        self.assertIn("**By status**", text)


if __name__ == "__main__":
    unittest.main()
