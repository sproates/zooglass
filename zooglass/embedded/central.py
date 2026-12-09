"""Bounded Central Portal requests; no redirects, proxy inheritance or automatic retries."""
import base64
import binascii
import http.client
import json
import math
import os
import re
from urllib.parse import urlencode, urlsplit
from uuid import UUID, uuid4

PORTAL = "https://central.sonatype.com"
PUBLIC_REPOSITORY = "https://repo.maven.apache.org/maven2"
MAX_ARTIFACT = 128 * 1024 * 1024
MAX_STATUS = 1024 * 1024
STATES = frozenset({"PENDING", "VALIDATING", "VALIDATED", "PUBLISHING", "PUBLISHED", "FAILED"})


class CentralError(ValueError):
    """Safe diagnostic: never includes credentials, remote bodies or transport exception text."""

    def __init__(self, operation, message, *, ambiguous=False, status=None):
        self.operation, self.ambiguous, self.status = operation, ambiguous, status
        suffix = "; reconcile the deployment before another mutation" if ambiguous else ""
        super().__init__(f"Central {operation}: {message}{suffix}")


def deployment_id(value):
    try:
        if not isinstance(value, str) or str(UUID(value)) != value:
            raise ValueError()
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Deployment ID must be a canonical UUID") from None
    return value


def staged_repository_url(value):
    return PORTAL + "/api/v1/publisher/deployment/" + deployment_id(value) + "/download"


def _relative_path(value):
    if not isinstance(value, str) or len(value) > 1024 or not re.fullmatch(r"[A-Za-z0-9_./-]+", value) \
            or any(part in ("", ".", "..") for part in value.split("/")):
        raise ValueError("Artifact path must be a safe relative Maven path")
    return value


def _https_request(method, url, headers, body, timeout, limit):
    """Read at most limit+1 bytes, including on HTTP errors; redirects remain ordinary responses."""
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc not in ("central.sonatype.com", "repo.maven.apache.org"):
        raise ValueError("Unexpected Central host")
    connection = http.client.HTTPSConnection(parsed.netloc, timeout=timeout)
    try:
        path = parsed.path + ("?" + parsed.query if parsed.query else "")
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        return response.status, response.read(limit + 1)
    finally:
        connection.close()


class CentralClient:
    def __init__(self, *, token_env="ZOOGLASS_CENTRAL_TOKEN", transport=None, timeout=30):
        if not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or not 0 < timeout <= 120:
            raise ValueError("Central timeout must be between 0 and 120 seconds")
        self._token_env = token_env
        self._transport = transport or _https_request
        self._timeout = timeout

    def _authorization(self):
        token = os.environ.get(self._token_env, "")
        try:
            decoded = base64.b64decode(token, validate=True)
            if not token or len(token) > 8192 or b":" not in decoded or any(c.isspace() for c in token):
                raise ValueError()
        except (ValueError, binascii.Error):
            raise CentralError("authentication", "set a valid base64 Portal user token in the credential environment") from None
        return "Bearer " + token

    def _request(self, operation, method, url, *, body=None, headers=None, authenticated=True,
                 expected=200, limit=MAX_STATUS, mutation=False):
        request_headers = dict(headers or {})
        request_headers["Accept-Encoding"] = "identity"
        request_headers["User-Agent"] = "ZooGlass-release"
        if authenticated:
            request_headers["Authorization"] = self._authorization()
        try:
            status, data = self._transport(method, url, request_headers, body, self._timeout, limit)
        except Exception:
            raise CentralError(operation, "request failed", ambiguous=mutation) from None
        if not isinstance(data, bytes) or len(data) > limit:
            raise CentralError(operation, "invalid or oversized response", ambiguous=mutation)
        if status != expected:
            # Even an HTTP error is not authority to replay a mutation automatically.
            safe_status = status if type(status) is int else None
            raise CentralError(operation, f"unexpected HTTP status {safe_status}", ambiguous=mutation, status=safe_status)
        return data

    def upload(self, bundle, name):
        if not isinstance(bundle, bytes) or not 0 < len(bundle) <= MAX_ARTIFACT:
            raise ValueError("Bundle must be nonempty bytes within the 128 MiB upload bound")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,200}", name):
            raise ValueError("Deployment name must be 1–200 safe ASCII characters")
        boundary = "zooglass-" + uuid4().hex
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="bundle"; filename="bundle.zip"\r\n'
                'Content-Type: application/octet-stream\r\n\r\n').encode() + bundle + f"\r\n--{boundary}--\r\n".encode()
        url = PORTAL + "/api/v1/publisher/upload?" + urlencode({"name": name, "publishingType": "USER_MANAGED"})
        result = self._request("upload", "POST", url, body=body,
                               headers={"Content-Type": "multipart/form-data; boundary=" + boundary},
                               expected=201, limit=128, mutation=True)
        try:
            return deployment_id(result.decode("ascii").strip())
        except (ValueError, UnicodeError):
            raise CentralError("upload", "invalid deployment ID response", ambiguous=True) from None

    def status(self, value):
        value = deployment_id(value)
        result = self._request("status", "POST", PORTAL + "/api/v1/publisher/status?" + urlencode({"id": value}))
        try:
            data = json.loads(result)
            if not isinstance(data, dict) or data.get("deploymentId") != value or data.get("deploymentState") not in STATES:
                raise ValueError()
            name, purls = data.get("deploymentName"), data.get("purls")
            if name is not None and (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,200}", name)):
                raise ValueError()
            if purls is not None and (not isinstance(purls, list) or len(purls) > 1000 or any(
                    not isinstance(purl, str) or not re.fullmatch(r"pkg:maven/[A-Za-z0-9_.@/-]{1,500}", purl) for purl in purls)):
                raise ValueError()
            return {key: data[key] for key in ("deploymentId", "deploymentState", "deploymentName", "purls") if key in data}
        except (ValueError, TypeError, UnicodeError):
            raise CentralError("status", "invalid deployment status response") from None

    def _mutate(self, operation, method, value):
        result = self._request(operation, method, PORTAL + "/api/v1/publisher/deployment/" + deployment_id(value),
                               expected=204, limit=0, mutation=True)
        if result:
            raise CentralError(operation, "unexpected response body", ambiguous=True)

    def publish(self, value):
        self._mutate("publish", "POST", value)

    def drop(self, value):
        self._mutate("drop", "DELETE", value)

    def download_staged(self, value, relative_path):
        return self._request("staged download", "GET", staged_repository_url(value) + "/" + _relative_path(relative_path),
                             limit=MAX_ARTIFACT)

    def download_public(self, relative_path):
        return self._request("public download", "GET", PUBLIC_REPOSITORY + "/" + _relative_path(relative_path),
                             authenticated=False, limit=MAX_ARTIFACT)
