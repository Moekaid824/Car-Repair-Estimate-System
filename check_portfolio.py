"""Run as a separate process with python check_portfolio.py."""
import os
import unittest

from portfolio import create_demo


class DemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["RENDER_EXTERNAL_HOSTNAME"] = "demo.onrender.com"
        cls.app = create_demo()
        cls.app.testing = True

    def setUp(self):
        self.client = self.app.test_client()
        self.assertIn(b"Portfolio demo", self.client.get("/", base_url="https://localhost").data)

    def test_access(self):
        self.assertEqual(self.client.get("/healthz", base_url="https://demo.onrender.com").data, b"ok")
        self.assertIn(self.client.get("/", base_url="https://invalid.example").status_code, (400, 404))
        for path in ["/account", "/ai-settings", "/api/decode-vin"]:
            self.assertEqual(self.client.get(path).status_code, 403)
        for path in ["/api/analyze-damage", "/logout", "/create"]:
            self.assertEqual(self.client.post(path).status_code, 403)

    def test_documents(self):
        for path in ["/create", "/estimate/3/edit", "/estimate/1", "/customers", "/invoices", "/estimates"]:
            self.assertEqual(self.client.get(path).status_code, 200)
        for path in ["/estimate/1/pdf", "/invoice/1/pdf"]:
            self.assertTrue(self.client.get(path).data.startswith(b"%PDF-"))

    def test_isolation_and_reset(self):
        second = self.app.test_client()
        second.get("/")
        with self.client.session_transaction() as session:
            token = session["request_csrf"]
        form = dict(customer_name="Test Visitor", phone="313-555-0110", vehicle_year="2024",
                    vehicle_make="Ford", vehicle_model="Focus", repair_description="Sample check",
                    _request_csrf=token, extra_costs="35", tax_rate="0")
        self.assertEqual(self.client.post("/create", data=form).location, "/estimate/4")
        self.assertIn(b"Test Visitor", self.client.get("/estimates").data)
        self.assertNotIn(b"Test Visitor", second.get("/estimates").data)
        self.client.post("/logout", data={"_request_csrf": token}, follow_redirects=True)
        self.assertNotIn(b"Test Visitor", self.client.get("/estimates").data)
        self.assertIn(b"Jordan Lee", self.client.get("/estimates").data)


if __name__ == "__main__":
    unittest.main()
