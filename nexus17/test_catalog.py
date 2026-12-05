import unittest
from policy_catalog import Inspection, inspect_policy

class CatalogTests(unittest.TestCase):
    def test_unseen_program(self):
        row = dict(unique_id_number="NEW", program_name="Future service",
                   required_documents_summary="You must bring proof.",
                   how_to_apply_or_enroll_online="Apply online.",
                   how_to_apply_or_enroll_by_mail="Mail your application.")
        facts = {"Online":"Blocked", "Mail":"Available"}
        trace = inspect_policy(Inspection(record=row, facts=facts))
        self.assertEqual(trace["status"], "Unknown")
        facts.update({"Documents ready":"Blocked","Mail":"Blocked"})
        trace = inspect_policy(Inspection(record=row, facts=facts))
        self.assertEqual(trace["first"], "Documents ready")
        self.assertEqual(len(trace["blockers"]), 2)
        self.assertEqual(trace["program"]["graph"]["checks"][0]["field"], "required_documents_summary")

    def test_missing_channels(self):
        row = dict(unique_id_number="NEW", program_name="Future service")
        trace = inspect_policy(Inspection(record=row,facts={}))
        self.assertEqual(trace["status"],"Unknown")
        self.assertEqual(trace["blockers"],[])


class LanguageTests(unittest.TestCase):
    row = dict(unique_id_number="NEW", program_name="Future service",
               how_to_apply_or_enroll_online="Apply online.",
               how_to_apply_or_enroll_by_phone="Call us. Help is available in more than 200 languages.")

    def test_language_support_is_read_from_the_record(self):
        routes = inspect_policy(Inspection(record=self.row, facts={}))["program"]["graph"]["routes"]["checks"]
        self.assertEqual({r["key"]: r["language"] for r in routes}, {"Online": False, "Phone": True})

    def test_english_only_routes_block_limited_english_households(self):
        facts = {"Online": "Available", "Phone": "Blocked", "English": "Blocked"}
        self.assertEqual(inspect_policy(Inspection(record=self.row, facts=facts))["status"], "Available")
        trace = inspect_policy(Inspection(record=self.row, facts=facts, language=True))
        self.assertEqual(trace["branches"], {"Online": "Blocked", "Phone": "Blocked"})
        self.assertEqual(trace["status"], "Blocked")
        facts.update(Phone="Available")  # the supported route still works without English
        self.assertEqual(inspect_policy(Inspection(record=self.row, facts=facts, language=True))["status"], "Available")
        facts.update(Phone="Blocked", English="Unknown")
        self.assertEqual(inspect_policy(Inspection(record=self.row, facts=facts, language=True))["status"], "Unknown")
