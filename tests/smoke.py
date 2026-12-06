"""Run against the published HTTP port. Only creates and spends test credits."""
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

BASE = os.environ.get("BASE_URL", "http://127.0.0.1:8080")


def call(path, *, post=False, token=None, key=None, body=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if key:
        headers["Idempotency-Key"] = key
    req = Request(
        BASE + path, headers=headers, method="POST" if post else "GET",
        data=json.dumps(body).encode() if body is not None else None,
    )
    try:
        response = urlopen(req, timeout=8)
    except HTTPError as error:
        response = error
    with response:
        return response.status, json.load(response)


class CalculatorTests(unittest.TestCase):
    def setUp(self):
        status, wallet = call("/wallets", post=True)
        self.assertEqual((status, wallet["balance"]), (201, 10))
        self.token = wallet["token"]

    def calculate(self, left="2", operator="+", right="3", key=None):
        return call("/calculate", post=True, token=self.token, key=key or str(uuid4()),
                    body={"left": left, "operator": operator, "right": right})

    def test_readiness_and_wallet_access(self):
        self.assertEqual(call("/health"), (200, {"status": "ready"}))
        self.assertEqual(call("/wallet")[0], 401)
        self.assertEqual(call("/wallet", token=self.token), (200, {"balance": 10}))

    def test_decimal_arithmetic(self):
        cases = [("0.1", "+", "0.2", "0.3"), ("2", "-", "5", "-3"),
                 ("1.5", "*", "12", "18"), ("1", "/", "4", "0.25")]
        for index, (left, op, right, expected) in enumerate(cases, 1):
            self.assertEqual(self.calculate(left, op, right),
                             (200, {"result": expected, "balance": 10 - index, "cost": 1}))

    def test_invalid_is_free(self):
        for args in [("1", "/", "0"), ("oops", "+", "1"), ("1", "?", "2")]:
            self.assertEqual(self.calculate(*args)[0], 400)
        self.assertEqual(call("/wallet", token=self.token)[1]["balance"], 10)

    def test_concurrent_retries_charge_once(self):
        key = str(uuid4())
        with ThreadPoolExecutor(4) as pool:
            replies = list(pool.map(lambda _: self.calculate(key=key), range(6)))
        for reply in replies:
            self.assertEqual(reply, (200, {"result": "5", "balance": 9, "cost": 1}))
        self.assertEqual(self.calculate(right="4", key=key)[0], 409)
        self.assertEqual(call("/wallet", token=self.token)[1]["balance"], 9)

    def test_concurrent_spending_stops_at_zero(self):
        with ThreadPoolExecutor(4) as pool:
            statuses = list(pool.map(lambda _: self.calculate()[0], range(12)))
        self.assertCountEqual(statuses, [200] * 10 + [402] * 2)
        self.assertEqual(call("/wallet", token=self.token)[1]["balance"], 0)

    def top_up(self, key, credits=25):
        return call("/wallet/top-up", post=True, token=self.token, key=key,
                    body={"credits": credits})

    def empty_wallet(self):
        for _ in range(10):
            self.assertEqual(self.calculate()[0], 200)

    def test_top_up_validation(self):
        self.assertEqual(call("/wallet/top-up", post=True, key=str(uuid4()))[0], 401)
        self.assertEqual(self.top_up("invalid")[0], 400)
        for credits in (0, 100, "25", 25.0, True):
            self.assertEqual(self.top_up(str(uuid4()), credits)[0], 400)
        self.assertEqual(self.top_up(str(uuid4()))[0], 409)

    def test_top_up_same_key_returns_original_receipt(self):
        self.empty_wallet()
        key = str(uuid4())
        with ThreadPoolExecutor(4) as pool:
            replies = list(pool.map(self.top_up, [key] * 4))
        receipt = (200, {"credits": 25, "balance": 25})
        self.assertEqual(replies, [receipt] * 4)
        self.assertEqual(self.calculate()[1]["balance"], 24)
        self.assertEqual(self.top_up(key, 50)[0], 409)
        self.assertEqual(self.top_up(key), receipt)
        self.assertEqual(call("/wallet", token=self.token), (200, {"balance": 24}))

    def test_concurrent_top_ups_with_distinct_keys_credit_once(self):
        self.empty_wallet()
        keys = [str(uuid4()) for _ in range(4)]
        with ThreadPoolExecutor(4) as pool:
            replies = list(pool.map(self.top_up, keys))
        self.assertCountEqual([status for status, _ in replies], [200, 409, 409, 409])
        self.assertEqual(call("/wallet", token=self.token), (200, {"balance": 25}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
