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
