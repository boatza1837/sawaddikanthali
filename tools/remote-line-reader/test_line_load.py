import unittest
from line_load_test import parse_test, matches

class LoadMessageTests(unittest.TestCase):
    def test_matches_exact_code_and_decimal(self):
        actual = parse_test("CANTEEN_LOAD run-1 100/100 CODE=ABCDEF012345 AMOUNT=49.99", "run-1")
        self.assertTrue(matches(actual, {"code": "ABCDEF012345", "amount": 4999}))
        self.assertFalse(matches(actual, {"code": "ABCDEF012345", "amount": 5001}))

    def test_rejects_bank_messages_wrong_run_and_invalid_numbers(self):
        self.assertIsNone(parse_test("เงินเข้า: 50.01 บาท", "run-1"))
        self.assertIsNone(parse_test("CANTEEN_LOAD run-2 001/100 CODE=ABCDEF012345 AMOUNT=50.01", "run-1"))
        self.assertIsNone(parse_test("CANTEEN_LOAD run-1 101/100 CODE=ABCDEF012345 AMOUNT=50.01", "run-1"))

if __name__ == "__main__":
    unittest.main()
