import importlib.util
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "..", "scripts", "retry_classifier.py")
SPEC = importlib.util.spec_from_file_location("retry_classifier", PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class RetryClassifierTests(unittest.TestCase):
    def test_connection_reset_is_transient(self):
        self.assertEqual(MODULE.classify("ConnectionResetError: connection reset"), "TRANSIENT")

    def test_read_timeout_is_transient(self):
        self.assertEqual(MODULE.classify("requests.exceptions.ReadTimeout: timed out"), "TRANSIENT")

    def test_dns_temporary_failure_is_transient(self):
        self.assertEqual(MODULE.classify("Temporary failure in name resolution"), "TRANSIENT")

    def test_http_503_is_transient(self):
        self.assertEqual(MODULE.classify("HTTPError: 503"), "TRANSIENT")

    def test_http_429_is_transient(self):
        self.assertEqual(MODULE.classify("HTTP 429 rate limit"), "TRANSIENT")

    def test_json_decode_vetoes_retry(self):
        self.assertEqual(MODULE.classify("HTTP 503 then JSONDecodeError: invalid JSON"), "NON_RETRYABLE")

    def test_schema_vetoes_retry(self):
        self.assertEqual(MODULE.classify("Schema validation failed"), "NON_RETRYABLE")

    def test_qa_vetoes_retry(self):
        self.assertEqual(MODULE.classify("Quality Gate failed"), "NON_RETRYABLE")

    def test_programming_error_vetoes_retry(self):
        self.assertEqual(MODULE.classify("TypeError: bad operand"), "NON_RETRYABLE")

    def test_auth_error_not_retryable(self):
        self.assertEqual(MODULE.classify("HTTPError: 403"), "NON_RETRYABLE")

    def test_unknown_exception_vetoes_transient_marker(self):
        self.assertEqual(
            MODULE.classify("HTTPError: 503\\nValueError: malformed response"),
            "NON_RETRYABLE")

    def test_unknown_error_fails_closed(self):
        self.assertEqual(MODULE.classify("worker exited with code 1"), "UNKNOWN")

    def test_empty_log_fails_closed(self):
        self.assertEqual(MODULE.classify(""), "UNKNOWN")


if __name__ == "__main__":
    unittest.main()
