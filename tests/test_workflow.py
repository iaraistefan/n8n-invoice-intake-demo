"""End-to-end tests: they call the published n8n webhook and check the answers.

Run through scripts/ci.sh, which imports the workflow, starts n8n and the mock LLM,
then runs this file. The RegexPath and CuiChecksum classes need no mock LLM, so CI also runs
them against the Docker setup from the README. Standard library only.
"""

import json
import os
import pathlib
import random
import time
import unittest
import urllib.error
import urllib.request

URL = os.environ.get("N8N_WEBHOOK_URL", "http://127.0.0.1:5678/webhook/invoice-intake")
SAMPLES = pathlib.Path(__file__).resolve().parent.parent / "samples"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never go through a proxy


def post(text, use_llm=False):
    data = json.dumps({"text": text, "use_llm": use_llm}).encode()
    request = urllib.request.Request(URL, data=data, headers={"Content-Type": "application/json"})
    try:
        with OPENER.open(request, timeout=30) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


def sample(name):
    return (SAMPLES / name).read_text(encoding="utf-8")


def cui_with_control(base):
    """Independent implementation of the Romanian CUI control digit (not copied from the workflow)."""
    key = "753217532"
    padded = str(base).zfill(9)
    total = sum(int(d) * int(k) for d, k in zip(padded, key))
    control = (total * 10) % 11
    return f"{base}{0 if control == 10 else control}"


def setUpModule():
    """Wait until the webhook itself answers.

    A health endpoint is not enough: n8n reports /healthz/readiness = 200 slightly before it has
    activated the published workflows, and until then the webhook answers 404 "not registered".
    """
    seconds = float(os.environ.get("N8N_WEBHOOK_WAIT_SECONDS", "120"))
    deadline = time.monotonic() + seconds
    last = "no attempt made"
    while time.monotonic() < deadline:
        try:
            status, body = post(sample("valid.txt"))
            if status != 404:
                return
            last = f"HTTP 404: {body.get('message')}"
        except (OSError, ValueError) as error:  # not listening yet, or not JSON yet
            last = repr(error)
        time.sleep(1)
    raise RuntimeError(f"{URL} did not answer within {seconds:.0f}s. Last result: {last}")


class RegexPath(unittest.TestCase):
    def test_valid_invoice_is_accepted(self):
        status, body = post(sample("valid.txt"))
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "accepted")
        self.assertEqual(body["reasons"], [])
        self.assertEqual(body["extraction_method"], "regex")
        invoice = body["invoice"]
        self.assertEqual(invoice["supplier_name"], "EXEMPLU DISTRIBUTIE SRL")
        self.assertEqual(invoice["supplier_cui"], "RO12345674")
        self.assertEqual(invoice["invoice_number"], "Seria EXM nr. 000123")
        self.assertEqual(invoice["issue_date"], "2026-11-28")
        self.assertEqual(invoice["currency"], "RON")
        self.assertEqual((invoice["net"], invoice["vat_rate"], invoice["vat"], invoice["total"]), (1000, 21, 210, 1210))

    def test_wrong_total_needs_review(self):
        status, body = post(sample("bad_total.txt"))
        self.assertEqual(status, 202)
        self.assertEqual(body["status"], "needs_review")
        self.assertIn("total_does_not_match_net_plus_vat", body["reasons"])

    def test_wrong_cui_needs_review(self):
        status, body = post(sample("bad_cui.txt"))
        self.assertEqual(status, 202)
        self.assertEqual(body["reasons"], ["invalid_cui_checksum"])

    def test_missing_date_needs_review(self):
        status, body = post(sample("missing_date.txt"))
        self.assertEqual(status, 202)
        self.assertEqual(body["reasons"], ["missing_issue_date"])

    def test_empty_text_needs_review(self):
        status, body = post("")
        self.assertEqual(status, 202)
        self.assertIn("missing_supplier_cui", body["reasons"])
        self.assertIn("missing_total", body["reasons"])

    def test_vat_not_matching_rate_needs_review(self):
        text = sample("valid.txt").replace("TVA 21%: 210.00", "TVA 21%: 190.00").replace("1210.00", "1190.00")
        status, body = post(text)
        self.assertEqual(status, 202)
        self.assertEqual(body["reasons"], ["vat_does_not_match_rate"])

    def test_windows_line_endings_and_bom_do_not_change_the_answer(self):
        text = "\ufeff" + sample("valid.txt").replace("\n", "\r\n")
        status, body = post(text)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["status"], "accepted")
        self.assertEqual(body["invoice"]["invoice_number"], "Seria EXM nr. 000123")
        self.assertEqual(body["invoice"]["supplier_name"], "EXEMPLU DISTRIBUTIE SRL")

    def test_future_date_needs_review(self):
        status, body = post(sample("valid.txt").replace("2026-11-28", "2099-01-01"))
        self.assertEqual(status, 202)
        self.assertEqual(body["reasons"], ["issue_date_in_future"])


class CuiChecksum(unittest.TestCase):
    def test_generated_cuis_agree_with_independent_implementation(self):
        rng = random.Random(20261202)
        for _ in range(12):
            base = rng.randint(10, 999_999_999)
            good = cui_with_control(base)
            bad = good[:-1] + str((int(good[-1]) + 1) % 10)
            for cui, expected in ((good, "accepted"), (bad, "needs_review")):
                with self.subTest(cui=cui):
                    _, body = post(sample("valid.txt").replace("RO12345674", cui))
                    self.assertEqual(body["status"], expected, body)
                    if expected == "needs_review":
                        self.assertEqual(body["reasons"], ["invalid_cui_checksum"])


class LlmPath(unittest.TestCase):
    def test_llm_answer_is_used(self):
        status, body = post(sample("valid.txt"), use_llm=True)
        self.assertEqual(status, 200)
        self.assertEqual(body["extraction_method"], "llm")
        self.assertIsNone(body["llm_error"])
        self.assertEqual(body["invoice"]["total"], 1210)

    def test_llm_answer_still_goes_through_the_checks(self):
        status, body = post(sample("bad_total.txt"), use_llm=True)
        self.assertEqual(status, 202)
        self.assertEqual(body["extraction_method"], "llm")
        self.assertIn("total_does_not_match_net_plus_vat", body["reasons"])

    def test_llm_http_error_falls_back_to_regex(self):
        status, body = post(sample("valid.txt") + "Note: MOCK_FAIL\n", use_llm=True)
        self.assertEqual(status, 200)
        self.assertEqual(body["extraction_method"], "regex_fallback")
        self.assertTrue(body["llm_error"])
        self.assertEqual(body["status"], "accepted")

    def test_llm_non_json_answer_falls_back_to_regex(self):
        status, body = post(sample("valid.txt") + "Note: MOCK_GARBAGE\n", use_llm=True)
        self.assertEqual(status, 200)
        self.assertEqual(body["extraction_method"], "regex_fallback")
        self.assertTrue(body["llm_error"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
