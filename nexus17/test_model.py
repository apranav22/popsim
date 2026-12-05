import itertools
import json
import unittest
from pathlib import Path

from fastapi import HTTPException
from api import combine, ingest, simulate, Scenario, Upload


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.cases = ingest(Upload(format="csv", content=Path("public/fixture.csv").read_text()))

    def test_truth_tables(self):
        for left, right in itertools.product((True, None, False), repeat=2):
            ranks = [False, None, True]
            pair = sorted([left, right], key=ranks.index)
            self.assertIs(combine([left, right]), pair[0])
            self.assertIs(combine([left, right], True), pair[1])

    def test_counterfactual_minutes(self):
        request = Scenario(record=self.cases[0], patch={"available_minutes": 45})
        result = simulate(request)
        self.assertEqual(result["baseline"]["first"], "Requested proof deliverable")
        self.assertIs(result["scenario"]["steps"]["Requested proof deliverable"], True)
        self.assertIsNone(result["scenario"]["status"])
        self.assertEqual(self.cases[0]["available_minutes"], 20)
        self.assertEqual(result, simulate(request))

    def test_alternative_and_waiver(self):
        self.assertTrue(simulate(Scenario(record=self.cases[1]))["baseline"]["status"])
        result = simulate(Scenario(record=self.cases[0], patch={"fax": True}))
        self.assertTrue(result["scenario"]["steps"]["Requested proof deliverable"])

    def test_all_blockers(self):
        result = simulate(Scenario(record=self.cases[0], patch={"application": False}))["scenario"]
        self.assertEqual(result["blockers"], ["Application filed", "Requested proof deliverable"])

    def test_contract(self):
        partial = simulate(Scenario(record=self.cases[0], patch={"application": None}))["scenario"]
        self.assertIsNone(partial["exact_first"])
        self.assertEqual(partial["first"], "Requested proof deliverable")
        self.assertEqual(ingest(Upload(format="json", content=json.dumps(self.cases))), self.cases)
        for patch in ({"available_hours": 2}, {"visit_minutes": -1}, {"available_minutes": "1h"}, {"fax": 1}):
            with self.assertRaises(HTTPException):
                simulate(Scenario(record=self.cases[0], patch=patch))

