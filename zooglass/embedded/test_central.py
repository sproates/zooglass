"""Portal wire-contract and credential boundaries, without live network requests."""
import base64
import json
import unittest
from unittest.mock import Mock, patch

from central import CentralClient, CentralError, MAX_ARTIFACT, PUBLIC_REPOSITORY, _https_request, staged_repository_url

ID = "28570f16-da32-4c14-bd2e-c1acc0782365"
TOKEN = base64.b64encode(b"test-user:test-secret").decode()
PATH = "io/zooglass/zooglass-embedded/0.1.0/zooglass-embedded-0.1.0.jar"


class CentralClientTest(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict("os.environ", {"ZOOGLASS_CENTRAL_TOKEN": TOKEN})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.transport = Mock(return_value=(200, b"artifact"))
        self.client = CentralClient(transport=self.transport)

    def test_upload_is_user_managed_single_part_and_returns_deployment_id(self):
        self.transport.return_value = 201, ID.encode()
        self.assertEqual(ID, self.client.upload(b"ZIP-PAYLOAD", "embedded-0.1.0-sha256"))
        method, url, headers, body, timeout, limit = self.transport.call_args.args
        self.assertEqual("POST", method)
        self.assertEqual("https://central.sonatype.com/api/v1/publisher/upload?name=embedded-0.1.0-sha256&publishingType=USER_MANAGED", url)
        self.assertEqual("Bearer " + TOKEN, headers["Authorization"])
        self.assertEqual("ZooGlass-release", headers["User-Agent"])
        boundary = headers["Content-Type"].split("boundary=")[1].encode()
        self.assertEqual(b'--' + boundary + b'\r\nContent-Disposition: form-data; name="bundle"; filename="bundle.zip"\r\n'
                         b'Content-Type: application/octet-stream\r\n\r\nZIP-PAYLOAD\r\n--' + boundary + b'--\r\n', body)
        self.assertEqual((30, 128), (timeout, limit))

    def test_status_accepts_only_known_state_and_matching_identity_and_excludes_errors(self):
        for state in ("PENDING", "VALIDATING", "VALIDATED", "PUBLISHING", "PUBLISHED", "FAILED"):
            expected = {"deploymentId": ID, "deploymentName": "release-0.1.0", "deploymentState": state,
                        "purls": ["pkg:maven/io.zooglass/zooglass-embedded@0.1.0"]}
            self.transport.return_value = 200, json.dumps({**expected, "errors": TOKEN}).encode()
            self.assertEqual(expected, self.client.status(ID))
        method, url, *_ = self.transport.call_args.args
        self.assertEqual("POST", method)
        self.assertEqual("https://central.sonatype.com/api/v1/publisher/status?id=" + ID, url)
        for body in (b"not-json", b"[]", b"null", b"{}", b'"secret"',
                     json.dumps({"deploymentId": ID, "deploymentState": "NEW_STATE"}).encode(),
                     json.dumps({"deploymentId": "other", "deploymentState": "VALIDATED"}).encode(),
                     json.dumps({"deploymentId": ID, "deploymentState": []}).encode(),
                     json.dumps({"deploymentId": ID, "deploymentState": "VALIDATED", "purls": [TOKEN]}).encode()):
            with self.subTest(body=body):
                self.transport.return_value = 200, body
                with self.assertRaisesRegex(CentralError, "invalid deployment status"):
                    self.client.status(ID)

    def test_publish_and_drop_use_exact_deployment_endpoint(self):
        self.transport.return_value = 204, b""
        self.client.publish(ID)
        self.client.drop(ID)
        self.assertEqual(["POST", "DELETE"], [call.args[0] for call in self.transport.call_args_list])
        self.assertTrue(all(call.args[2]["User-Agent"] == "ZooGlass-release"
                            for call in self.transport.call_args_list))
        self.assertTrue(all(call.args[1] == "https://central.sonatype.com/api/v1/publisher/deployment/" + ID
                            for call in self.transport.call_args_list))

    def test_staged_download_is_deployment_specific_public_download_never_reads_credentials(self):
        self.assertEqual(b"artifact", self.client.download_staged(ID, PATH))
        self.assertEqual(staged_repository_url(ID) + "/" + PATH, self.transport.call_args.args[1])
        self.assertEqual("ZooGlass-release", self.transport.call_args.args[2]["User-Agent"])
        self.assertEqual("Bearer " + TOKEN, self.transport.call_args.args[2]["Authorization"])
        with patch.dict("os.environ", {"ZOOGLASS_CENTRAL_TOKEN": "invalid\nsecret"}):
            self.assertEqual(b"artifact", self.client.download_public(PATH))
        self.assertEqual(PUBLIC_REPOSITORY + "/" + PATH, self.transport.call_args.args[1])
        self.assertNotIn("Authorization", self.transport.call_args.args[2])
        self.assertEqual("ZooGlass-release", self.transport.call_args.args[2]["User-Agent"])

    def test_unsafe_inputs_fail_before_network(self):
        for value in ("", "../id", ID.upper(), "https://other/", ID + "?token=secret"):
            with self.assertRaises(ValueError):
                self.client.status(value)
        for path in ("/absolute", "../other", "a/../b", "a//b", "a/./b", "https://other/a", "a?x", "a%2fb", "a\\b", "a#b"):
            with self.assertRaises(ValueError):
                self.client.download_public(path)
        for name in ("", "a\r\nHeader:secret", "a/b", "x" * 201):
            with self.assertRaises(ValueError):
                self.client.upload(b"zip", name)
        for bundle in (b"", "not bytes"):
            with self.assertRaises(ValueError):
                self.client.upload(bundle, "safe")
        self.transport.assert_not_called()

    def test_bad_or_missing_credentials_fail_without_exposure(self):
        for token in ("", "secret", TOKEN + "\n", "a:b", "%%"):
            with patch.dict("os.environ", {"ZOOGLASS_CENTRAL_TOKEN": token}):
                with self.assertRaises(CentralError) as failure:
                    self.client.status(ID)
                if token:
                    self.assertNotIn(token, str(failure.exception))
        self.transport.assert_not_called()

    def test_transport_errors_are_redacted_and_mutations_never_retry(self):
        self.transport.side_effect = TimeoutError("transport leaked " + TOKEN)
        for operation in (lambda: self.client.upload(b"zip", "safe"), lambda: self.client.publish(ID), lambda: self.client.drop(ID)):
            self.transport.reset_mock()
            with self.assertRaises(CentralError) as failure:
                operation()
            self.assertTrue(failure.exception.ambiguous)
            self.assertNotIn(TOKEN, str(failure.exception))
            self.assertIsNone(failure.exception.__cause__)
            self.transport.assert_called_once()
        with self.assertRaises(CentralError) as failure:
            self.client.status(ID)
        self.assertFalse(failure.exception.ambiguous)

    def test_unexpected_http_redirect_and_bad_upload_response_are_not_retried(self):
        for status, body in ((200, ID.encode()), (302, b"redirect " + TOKEN.encode()), (429, b"slow"),
                             (500, TOKEN.encode()), (201, b"not-uuid"), (201, b"x" * 129)):
            self.transport.reset_mock()
            self.transport.return_value = status, body
            with self.assertRaises(CentralError) as failure:
                self.client.upload(b"zip", "safe")
            self.assertTrue(failure.exception.ambiguous)
            self.assertNotIn(TOKEN, str(failure.exception))
            self.transport.assert_called_once()

    def test_read_bound_and_timeout_are_enforced(self):
        for timeout in (0, -1, 121, float("inf"), float("nan"), "30"):
            with self.assertRaises(ValueError):
                CentralClient(timeout=timeout)
        with patch("central.MAX_ARTIFACT", 3):
            with self.assertRaises(ValueError):
                self.client.upload(b"four", "safe")
        self.transport.return_value = 200, b"x" * (1024 * 1024 + 1)
        with self.assertRaisesRegex(CentralError, "oversized"):
            self.client.status(ID)
        self.assertEqual(MAX_ARTIFACT, 128 * 1024 * 1024)

    def test_status_identifies_release_client_at_https_boundary(self):
        response = Mock()
        connection = Mock()
        connection.getresponse.return_value = response

        def receive(method, path, *, body, headers):
            # Central rejected requests without client identification before authentication.
            identified = headers.get("User-Agent") == "ZooGlass-release"
            response.status = 200 if identified else 403
            response.read.return_value = json.dumps({
                "deploymentId": ID, "deploymentState": "PUBLISHED"
            }).encode() if identified else b"<html>Forbidden</html>"

        connection.request.side_effect = receive
        with patch("central.http.client.HTTPSConnection", return_value=connection):
            self.assertEqual("PUBLISHED", CentralClient().status(ID)["deploymentState"])
        connection.request.assert_called_once()
        self.assertEqual("Bearer " + TOKEN, connection.request.call_args.kwargs["headers"]["Authorization"])
        connection.close.assert_called_once()

    def test_production_transport_never_follows_redirect_and_bounds_response(self):
        response = Mock(status=302)
        response.read.return_value = b"redirect"
        connection = Mock()
        connection.getresponse.return_value = response
        with patch("central.http.client.HTTPSConnection", return_value=connection) as factory:
            self.assertEqual((302, b"redirect"), _https_request("POST", "https://central.sonatype.com/path?id=123",
                                                              {"Authorization": "Bearer " + TOKEN}, b"zip", 7, 12))
        factory.assert_called_once_with("central.sonatype.com", timeout=7)
        connection.request.assert_called_once_with("POST", "/path?id=123", body=b"zip", headers={"Authorization": "Bearer " + TOKEN})
        response.read.assert_called_once_with(13)
        connection.close.assert_called_once()
        with self.assertRaises(ValueError):
            _https_request("GET", "https://evil.example/path", {}, None, 7, 12)


if __name__ == "__main__":
    unittest.main()
