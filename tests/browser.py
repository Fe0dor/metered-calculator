"""Exercise the calculator in Chrome against the same server as the HTTP tests."""
import unittest
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from smoke import BASE, call


class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        cls.browser = playwright.chromium.launch(channel="chrome")
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.context = self.browser.new_context()
        self.addCleanup(self.context.close)
        self.page = self.context.new_page()
        self.page.goto(BASE)
        expect(self.page.locator("#balance")).to_have_text("10 кр.")
        self.token = self.page.evaluate("localStorage.getItem('metered-calculator.wallet')")

    def lose_first_receipt(self):
        # Forward to the real server, then discard its first committed response.
        attempts = []

        def intercept(route):
            response = route.fetch()
            self.assertEqual(response.status, 200)
            attempts.append((route.request.headers["idempotency-key"], route.request.post_data_json))
            if len(attempts) == 1:
                route.abort()
            else:
                route.fulfill(response=response)

        self.page.route("**/calculate", intercept)
        return attempts

    def test_reload_replays_last_credit(self):
        for _ in range(9):
            status, _ = call("/calculate", post=True, token=self.token, key=str(uuid4()),
                             body={"left": "1", "operator": "+", "right": "1"})
            self.assertEqual(status, 200)
        page = self.page
        page.reload()
        expect(page.locator("#balance")).to_have_text("1 кр.")
        page.locator("#left").fill("7")
        page.locator("#op").select_option("*")
        page.locator("#right").fill("8")
        attempts = self.lose_first_receipt()
        page.locator("#submit").click()
        expect(page.locator("#status")).not_to_have_text("")
        self.assertEqual(call("/wallet", token=self.token), (200, {"balance": 0}))

        page.reload()
        expect(page.locator("#balance")).to_have_text("0 кр.")
        expect(page.locator("#left")).to_have_value("7")
        expect(page.locator("#right")).to_have_value("8")
        expect(page.locator("#op")).to_have_value("*")
        page.locator("#submit").click(timeout=5000)
        expect(page.locator("#result")).to_have_text("56")
        expect(page.locator("#submit")).to_be_disabled()
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0], attempts[1])
        self.assertEqual(call("/wallet", token=self.token), (200, {"balance": 0}))

    def test_two_tabs_share_live_balance_after_replay(self):
        first = self.page
        second = self.context.new_page()
        second.goto(BASE)
        expect(second.locator("#balance")).to_have_text("10 кр.")
        attempts = self.lose_first_receipt()
        first.locator("#submit").click()
        expect(first.locator("#status")).not_to_have_text("")
        second.locator("#left").fill("20")
        second.locator("#submit").click()
        expect(second.locator("#result")).to_have_text("24")
        expect(second.locator("#balance")).to_have_text("8 кр.")
        expect(first.locator("#balance")).to_have_text("8 кр.")

        first.locator("#submit").click()
        expect(first.locator("#result")).to_have_text("16")
        expect(first.locator("#submit")).to_be_enabled()
        expect(first.locator("#balance")).to_have_text("8 кр.")
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0], attempts[1])

        first.locator("#submit").click()
        expect(second.locator("#balance")).to_have_text("7 кр.")
        expect(first.locator("#balance")).to_have_text("7 кр.")
        self.assertEqual(call("/wallet", token=self.token), (200, {"balance": 7}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
