import http.server
import importlib.util
import io
import json
import os
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

from volunteer.__main__ import start_session
from volunteer.engine import (
    READ_IDLE_SECONDS, TRANSFER_BYTES, Collector, HTTPSChecks, TimeWindow, Verification,
    _resolve_public, optional_fields,
)
from volunteer.examples import sample
from volunteer.profile import Endpoint, Profile, endpoint_from, load_profile
from volunteer.report import make_zip, read_zip, report_json, save_report

OFFLINE_PROFILE = Profile("unconfigured", "", {}, None)


class VolunteerReports(unittest.TestCase):
    def test_archive_has_only_reviewed_fields_and_neutral_metadata(self):
        report = sample(1)
        archive = make_zip(report)
        self.assertEqual(archive, make_zip(report))
        self.assertEqual(read_zip(archive), report)
        with zipfile.ZipFile(io.BytesIO(archive)) as unpacked:
            self.assertEqual(unpacked.namelist(), ["report.json"])
            self.assertEqual(unpacked.getinfo("report.json").date_time, (1980, 1, 1, 0, 0, 0))
            self.assertEqual(unpacked.read("report.json").decode(), report_json(report))
            self.assertFalse(unpacked.comment)

    def test_local_report_file_is_private_and_existing_file_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.zip"
            save_report(sample(1), path)
            if os.name != "nt":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                save_report(sample(2), path)
            self.assertEqual(read_zip(path.read_bytes()), sample(1))

    def test_report_validation_rejects_altered_archive_and_unknown_fields(self):
        raw = io.BytesIO()
        with zipfile.ZipFile(raw, "w") as archive:
            archive.writestr("../report.json", report_json(sample(1)))
        with self.assertRaises(ValueError):
            read_zip(raw.getvalue())
        archive = make_zip(sample(1))
        with self.assertRaises(ValueError):
            read_zip(archive[:50])
        with self.assertRaises(ValueError):
            read_zip(archive + b"appended")
        raw = io.BytesIO()
        with zipfile.ZipFile(raw, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("report.json", " " * (65 * 1024))
        with self.assertRaises(ValueError):
            read_zip(raw.getvalue())
        with self.assertRaises(ValueError):
            make_zip(dict(sample(1), source_ip="192.0.2.1"))
        with self.assertRaises(ValueError):
            make_zip(dict(sample(1), mode="offline"))

    def test_config_requires_ordinary_https_urls(self):
        for value in (
            "file:///tmp/x", "https://127.0.0.1/", "https://user@example.net/",
            "https://example.net/target?secret=1", "https://example.net:5300/",
            "https://printer.local/", "https://example.net/static/../x",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                endpoint_from(value)
        self.assertEqual(endpoint_from("https://EXAMPLE.NET/health").url, "https://example.net/health")
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "profile.json"
            config.write_text(
                '{"id":"empty","contact":"","checks":{},"verification_url":""}', encoding="utf-8",
            )
            self.assertFalse(load_profile(config).checks)

    def test_offline_fallback_does_not_use_network_after_verification(self):
        service = Endpoint("example.test", "/check")
        fake = Mock()
        fake.verify.return_value = Verification("unavailable")
        profile = Profile("example", "", {("international", "request"): service}, service)
        collector = Collector(profile, fake)
        with patch("volunteer.engine.has_proxy", return_value=False):
            self.assertEqual(collector.verify().status, "unavailable")
        with patch("volunteer.engine.getproxies", side_effect=AssertionError):
            report = collector.collect()
        self.assertEqual(report["mode"], "offline")
        self.assertEqual(report["verification"], "unavailable")
        self.assertTrue(all(row["outcome"] == "not-run" for row in report["attempts"]))
        fake.attempt.assert_not_called()
        self.assertNotIn("provider", report)

    def test_optional_context_and_explicit_cancellation(self):
        fake = Mock()
        endpoint = Endpoint("example.test", "/check")
        collector = Collector(Profile("example", "", {("international", "request"): endpoint}, None), fake)
        collector.cancelled.set()
        with patch("volunteer.engine.has_proxy", return_value=False):
            report = collector.collect(online=True)
        fake.attempt.assert_not_called()
        with self.assertRaises(ValueError):
            optional_fields(report, source="self-reported", provider="my phone")
        updated = optional_fields(report, source="self-reported", provider=" as1234 ", region="north")
        self.assertEqual(read_zip(make_zip(updated))["provider"], "AS1234")

    def test_system_proxy_prevents_direct_tests(self):
        fake = Mock()
        endpoint = Endpoint("example.test", "/check")
        collector = Collector(Profile("example", "", {("international", "request"): endpoint}, endpoint), fake)
        with patch("volunteer.engine.getproxies", return_value={"https": "http://proxy.test"}):
            self.assertEqual(collector.verify().status, "unavailable")
            self.assertEqual(collector.collect(online=True)["mode"], "offline")
        fake.verify.assert_not_called()
        fake.attempt.assert_not_called()

    def test_resolver_skips_nonpublic_addresses(self):
        record = (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("127.0.0.1", 443))
        window = Mock()
        window.remaining.side_effect = lambda maximum=None: min(.1, maximum or 2)
        with patch("socket.getaddrinfo", return_value=[record]), self.assertRaises(OSError):
            _resolve_public("example.test", window)

    def test_cancelling_interrupts_a_pending_read(self):
        cancelled = threading.Event()
        left, right = socket.socketpair()
        with left, right, TimeWindow(cancelled, 3) as window:
            left.settimeout(1)
            window.attach(left)
            cancelled.set()
            self.assertEqual(left.recv(1), b"")

    def test_terminal_consent_and_exact_preview(self):
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "report.zip"
            no = iter(["no"])
            self.assertEqual(start_session(OFFLINE_PROFILE, "en", destination, lambda _: next(no), lambda _: None), 0)
            self.assertFalse(destination.exists())
            yes = iter(["yes", "", "", "yes"])
            messages = []
            self.assertEqual(start_session(OFFLINE_PROFILE, "en", destination, lambda _: next(yes), messages.append), 0)
            self.assertIn(report_json(read_zip(destination.read_bytes())), messages)


@unittest.skipUnless(shutil.which("openssl"), "The local TLS fixture requires openssl")
class LocalHTTPSFixture(unittest.TestCase):
    def test_authorized_fixture_runs_normal_https_and_recovers_a_short_download(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            transfers = 0

            def log_message(self, *_):
                pass

            def do_HEAD(self):
                self.send_response(200)
                self.end_headers()

            def do_GET(self):
                if self.path == "/verify":
                    body = b'{"country":"IR","provider":"AS12345","ip":"192.0.2.2"}'
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path == "/download":
                    Handler.transfers += 1
                    self.send_response(200)
                    self.send_header("Content-Length", str(TRANSFER_BYTES))
                    self.end_headers()
                    if Handler.transfers == 1:
                        time.sleep(READ_IDLE_SECONDS + .15)
                    try:
                        self.wfile.write(b"x" * TRANSFER_BYTES)
                    except OSError:
                        pass
                else:
                    self.send_response(404)
                    self.end_headers()

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            cert, key, config = (folder / filename for filename in ("cert.pem", "key.pem", "test.conf"))
            config.write_text(
                "[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n"
                "[dn]\nCN=fixture.example.test\n[ext]\nsubjectAltName=DNS:fixture.example.test\n",
                encoding="ascii",
            )
            subprocess.run(
                ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                 "-keyout", str(key), "-out", str(cert), "-config", str(config)],
                check=True, capture_output=True, timeout=8,
            )
            with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                context.load_cert_chain(cert, key)
                server.socket = context.wrap_socket(server.socket, server_side=True)
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                self.addCleanup(worker.join, 2)
                destination = ("127.0.0.1", server.server_port)
                dns_fixture = (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, destination)
                transport = HTTPSChecks()
                transport.context = ssl.create_default_context(cafile=str(cert))
                host = "fixture.example.test"
                profile = Profile("local-fixture", "", {
                    ("international", "request"): Endpoint(host, "/health"),
                    ("international", "transfer"): Endpoint(host, "/download"),
                }, Endpoint(host, "/verify"))
                try:
                    with patch("volunteer.engine._resolve_public", return_value=dns_fixture), patch(
                        "volunteer.engine.has_proxy", return_value=False,
                    ):
                        collector = Collector(profile, transport)
                        self.assertEqual(collector.verify(), Verification("consistent", "AS12345"))
                        report = collector.collect(online=True)
                finally:
                    server.shutdown()
            result = [row for row in report["attempts"] if row["outcome"] != "not-run"]
            self.assertEqual([row["outcome"] for row in result], ["ok", "ok"])
            transfer = result[-1]
            self.assertGreater(transfer["throughput_kbps"], 0)
            self.assertEqual(Handler.transfers, 2)
            self.assertIn("stalled", [event["event"] for event in transfer["events"]])
            self.assertIn("reconnected", [event["event"] for event in transfer["events"]])
            payload = report_json(read_zip(make_zip(report)))
            self.assertNotIn(host, payload)
            self.assertNotIn("192.0.2.2", payload)
            self.assertNotIn("AS12345", payload)
            self.assertEqual(json.loads(payload), report)


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "The desktop check requires Qt for Python")
class DesktopOfflineFixture(unittest.TestCase):
    def test_persian_desktop_consent_and_review_match_the_cli_format(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QElapsedTimer, Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication

        from volunteer.desktop import Window

        app = QApplication.instance() or QApplication([])
        window = Window(OFFLINE_PROFILE)
        window.show()
        self.addCleanup(window.close)
        self.assertFalse(window.offline_button.isEnabled())
        window.language.setCurrentIndex(1)
        app.processEvents()
        self.assertEqual(window.layoutDirection(), Qt.LayoutDirection.RightToLeft)
        with patch.object(HTTPSChecks, "attempt", side_effect=AssertionError), patch.object(
            HTTPSChecks, "verify", side_effect=AssertionError,
        ):
            window.consent.click()
            window.offline_button.click()
            wait = QElapsedTimer()
            wait.start()
            while window.pages.currentIndex() != 2 and wait.elapsed() < 4000:
                QTest.qWait(20)
        self.assertEqual(window.pages.currentIndex(), 2)
        window.provider_choice.setCurrentIndex(1)
        window.provider_input.setText("AS12345")
        window.region.setCurrentIndex(window.region.findData("north"))
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "review.zip"
            with patch("volunteer.desktop.QFileDialog.getSaveFileName", return_value=(str(output), "")):
                window.save.click()
            report = read_zip(output.read_bytes())
            self.assertEqual((report["provider"], report["region"]), ("AS12345", "north"))
            self.assertEqual(window.json_view.toPlainText(), report_json(report))
        window.restart.click()
        self.assertEqual(window.pages.currentIndex(), 0)
        self.assertFalse(window.consent.isChecked())


if __name__ == "__main__":
    unittest.main()
