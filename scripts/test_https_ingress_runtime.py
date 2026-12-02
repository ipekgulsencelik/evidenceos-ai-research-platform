"""Real Nginx ingress admission-control acceptance, on loopback Docker ONLY.

A disposable container with an ephemeral, self-signed TLS certificate and a
synthetic Nginx upstream. The published port is ALWAYS 127.0.0.1 only.
No real app, credentials, production data, external DNS or public listener.
"""

from __future__ import annotations

import http.client
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path

from test_https_ingress_reference import ROOT, TEMPLATE, render_for_syntax_check

# No production host, cert or application data is used.
HOST = "research.example.invalid"
_TLS_PORT = re.compile(r"127\.0\.0\.1:(\d+)\b")
_DOCKER = shutil.which("docker")
_OPENSSL = shutil.which("openssl")

# The only backend is *inside the same isolated test container*. It
# responds with fixed synthetic text and safe observed proxy headers.
FAKE_UPSTREAM = """
server {
    listen 9000;
    server_name _;
    access_log off;
    location / {
        add_header Content-Security-Policy "script-src 'nonce-synthetic'" always;
        add_header X-Test-Upstream-Host $host always;
        add_header X-Test-Forwarded-For $http_x_forwarded_for always;
        add_header X-Test-Forwarded-Proto $http_x_forwarded_proto always;
        add_header X-Test-Forwarded-Host $http_x_forwarded_host always;
        add_header X-Test-Forwarded-Port $http_x_forwarded_port always;
        return 200 "synthetic-upstream";
    }
}
"""


def _command(args: list[str], *, timeout: int = 40) -> str:
    result = subprocess.run(
        args, check=False, capture_output=True, text=True, timeout=timeout
    )
    if result.returncode:
        # Never print credentials, Docker environment or raw request data.
        raise RuntimeError("Disposable ingress container operation failed")
    return result.stdout.strip()


@unittest.skipUnless(
    sys.platform.startswith("linux") and _DOCKER and _OPENSSL,
    "Real loopback ingress acceptance requires Linux Docker and OpenSSL",
)
class IngressRuntimeAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="evidenceos-nginx-runtime-")
        cls._container_id = None
        try:
            root = Path(cls._tmp.name)
            config = render_for_syntax_check(TEMPLATE.read_text(encoding="utf-8"))
            (root / "nginx.conf").write_text(config + FAKE_UPSTREAM, encoding="utf-8")
            cert, key = root / "fullchain.pem", root / "privkey.pem"
            _command([
                str(_OPENSSL), "req", "-x509", "-newkey", "rsa:2048",
                "-keyout", str(key), "-out", str(cert),
                "-days", "1", "-nodes", "-subj", f"/CN={HOST}",
                "-addext", f"subjectAltName=DNS:{HOST}",
            ])
            # The Docker port publisher binds ONLY host loopback. There
            # is no public network listener or external upstream.
            cls._container_id = _command([
                str(_DOCKER), "run", "-d", "--rm",
                "-p", "127.0.0.1::8443",
                "--security-opt", "no-new-privileges:true",
                "--cap-drop", "NET_RAW",
                "-v", f"{root / 'nginx.conf'}:/etc/nginx/conf.d/default.conf:ro",
                "-v", f"{cert}:/etc/nginx/ingress-tls/fullchain.pem:ro",
                "-v", f"{key}:/etc/nginx/ingress-tls/privkey.pem:ro",
                "nginx:stable-alpine@sha256:8eb04fe3b385090e9aa02961f77398ad09b6bf33ab07f6669a5bb7acce22c0d3",
            ])
            for _ in range(25):
                try:
                    output = _command([
                        str(_DOCKER), "port", cls._container_id, "8443/tcp"
                    ])
                    match = _TLS_PORT.search(output)
                    if match is None:
                        raise RuntimeError("Published port is not loopback-only")
                    cls.port = int(match.group(1))
                    with closing(cls._connection()) as con:
                        con.request("GET", "/", headers={"Host": HOST})
                        response = con.getresponse()
                        response.read()
                        if response.status != 200:
                            raise OSError("Test upstream not yet responding")
                    break
                except (OSError, RuntimeError):
                    time.sleep(0.2)
            else:
                raise RuntimeError("Disposable TLS ingress failed to become ready")
        except BaseException:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls) -> None:
        if getattr(cls, "_container_id", None) is not None:
            subprocess.run(
                [str(_DOCKER), "rm", "-f", cls._container_id],
                capture_output=True, text=True, check=False, timeout=40,
            )
            cls._container_id = None
        if getattr(cls, "_tmp", None) is not None:
            cls._tmp.cleanup()
            cls._tmp = None

    @classmethod
    def _connection(cls) -> http.client.HTTPSConnection:
        # NEVER use an unverified TLS context outside this disposable
        # self-signed loopback test; the production path requires PKI.
        context = ssl._create_unverified_context()
        return http.client.HTTPSConnection(
            "127.0.0.1", cls.port, timeout=5, context=context
        )

    def test_01_tls_host_and_security_headers(self) -> None:
        with closing(self._connection()) as con:
            con.request("GET", "/probe", headers={"Host": HOST})
            response = con.getresponse()
            self.assertEqual(response.status, 200)
            self.assertEqual(response.read(), b"synthetic-upstream")
            self.assertEqual(response.getheader("Strict-Transport-Security"), "max-age=31536000")
            self.assertEqual(response.getheader("Cache-Control"), None)
            self.assertEqual(response.getheader("Content-Security-Policy"), "script-src 'nonce-synthetic'")
            self.assertEqual(response.getheader("X-Test-Upstream-Host"), HOST)

    def test_02_unknown_host_rejected_before_proxying(self) -> None:
        with closing(self._connection()) as con:
            con.request("GET", "/", headers={"Host": "unapproved.example.invalid"})
            response = con.getresponse()
            self.assertEqual(response.status, 421)
            self.assertNotEqual(response.read(), b"synthetic-upstream")

    def test_03_client_forwarded_headers_are_replaced(self) -> None:
        with closing(self._connection()) as con:
            con.request("GET", "/probe", headers={
                "Host": HOST,
                "X-Forwarded-For": "8.8.8.8",
                "X-Forwarded-Host": "attacker.invalid",
                "X-Forwarded-Proto": "http",
                "X-Forwarded-Port": "1234",
            })
            response = con.getresponse()
            self.assertEqual(response.status, 200)
            forwarded = response.getheader("X-Test-Forwarded-For")
            self.assertIsNotNone(forwarded)
            self.assertNotIn("8.8.8.8", forwarded)
            self.assertEqual(response.getheader("X-Test-Forwarded-Host"), HOST)
            self.assertEqual(response.getheader("X-Test-Forwarded-Proto"), "https")
            self.assertEqual(response.getheader("X-Test-Forwarded-Port"), "443")
            response.read()

    def test_04_oversized_content_length_is_rejected_before_body_upload(self) -> None:
        # Send only headers: a Content-Length > client_max_body_size
        # should immediately be rejected without a large body allocation.
        with closing(self._connection()) as con:
            con.putrequest("POST", "/api/v1/projects", skip_host=True)
            con.putheader("Host", HOST)
            con.putheader("Content-Type", "application/json")
            con.putheader("Content-Length", str(10 * 1024 * 1024 + 1))
            con.endheaders()
            response = con.getresponse()
            self.assertEqual(response.status, 413)
            response.read()

    def test_05_rapid_anonymous_login_requests_throttled(self) -> None:
        statuses: list[int] = []
        with closing(self._connection()) as con:
            for _ in range(18):
                con.request("GET", "/auth/login", headers={"Host": HOST})
                response = con.getresponse()
                statuses.append(response.status)
                response.read()
        self.assertIn(200, statuses)
        self.assertIn(429, statuses)
        self.assertTrue(all(x in (200, 429) for x in statuses))

    def test_06_global_anonymous_rate_limit_enforced(self) -> None:
        statuses: list[int] = []
        with closing(self._connection()) as con:
            for _ in range(90):
                con.request("GET", "/api/v1/health/live", headers={"Host": HOST})
                response = con.getresponse()
                statuses.append(response.status)
                response.read()
        self.assertIn(429, statuses)
        self.assertTrue(all(x in (200, 429) for x in statuses))


if __name__ == "__main__":
    unittest.main()
