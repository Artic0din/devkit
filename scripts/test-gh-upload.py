#!/usr/bin/env python3
"""Offline tests for scripts/gh-upload with a fake gh on PATH and a local upload server."""

from __future__ import annotations

import contextlib
import http.client
import http.server
import importlib.machinery
import importlib.util
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parent / "gh-upload"
loader = importlib.machinery.SourceFileLoader("gh_upload", str(SCRIPT))
spec = importlib.util.spec_from_loader("gh_upload", loader)
assert spec is not None
gh_upload = importlib.util.module_from_spec(spec)
loader.exec_module(gh_upload)

TOKEN = "gho_faketoken1234567890"
FAKE_GH = f"""#!/bin/sh
case "$*" in
  "auth token --hostname github.com") echo {TOKEN} ;;
  "api --hostname github.com repos/owner/repo --jq .id") echo 42 ;;
  *) echo "unexpected gh $*" >&2; exit 1 ;;
esac
"""


class Handler(http.server.BaseHTTPRequestHandler):
    requests: list[dict[str, object]] = []
    status = 201
    content_type = "application/json"
    body: bytes | None = None
    location: str | None = None

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        length = int(self.headers["Content-Length"])
        url = urllib.parse.urlparse(self.path)
        Handler.requests.append(
            {
                "path": url.path,
                "query": {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()},
                "auth": self.headers["Authorization"],
                "type": self.headers["Content-Type"],
                "body": self.rfile.read(length),
            }
        )
        number = len(Handler.requests)
        data = Handler.body or json.dumps(
            {"url": f"https://github.com/user-attachments/assets/{number}"}
        ).encode()
        self.send_response(Handler.status)
        self.send_header("Content-Type", Handler.content_type)
        if Handler.location:
            self.send_header("Location", Handler.location)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args: object) -> None:
        pass


class GhUploadTest(unittest.TestCase):
    def setUp(self) -> None:
        Handler.requests = []
        Handler.status = 201
        Handler.content_type = "application/json"
        Handler.body = None
        Handler.location = None
        self.server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.dir = Path(tempfile.mkdtemp())
        bin_dir = self.dir / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(FAKE_GH)
        (bin_dir / "gh").chmod(0o755)
        path = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"
        for patcher in (
            patch.dict(os.environ, {"PATH": path}),
            patch.object(gh_upload, "UPLOAD_URL", f"{self.base}/assets"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def run_main(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = gh_upload.main(list(args))
            except SystemExit as exit_:
                code = int(exit_.code or 0)
        return code, out.getvalue(), err.getvalue()

    def write(self, name: str, data: bytes = b"bytes") -> str:
        path = self.dir / name
        path.write_bytes(data)
        return str(path)

    def test_image_prints_markdown_and_video_prints_bare_url(self) -> None:
        code, out, err = self.run_main(
            "-R", "owner/repo", self.write("before.png", b"\x89PNG"), self.write("demo.mp4")
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(
            out.splitlines(),
            [
                "![before](https://github.com/user-attachments/assets/1)",
                "https://github.com/user-attachments/assets/2",
            ],
        )
        first = Handler.requests[0]
        self.assertEqual(
            first["query"],
            {"name": "before.png", "content_type": "image/png", "repository_id": "42"},
        )
        self.assertEqual(first["auth"], f"Bearer {TOKEN}")
        self.assertEqual(first["type"], "image/png")
        self.assertEqual(first["body"], b"\x89PNG")
        self.assertEqual(Handler.requests[1]["query"]["content_type"], "video/mp4")

    def test_alt_text_escapes_brackets(self) -> None:
        code, out, err = self.run_main("-R", "owner/repo", self.write("Before [wide].png"))
        self.assertEqual(code, 0, err)
        self.assertEqual(out.strip(), "![Before \\[wide\\]](https://github.com/user-attachments/assets/1)")

    def test_repository_is_required(self) -> None:
        code, _, err = self.run_main(self.write("shot.png"))
        self.assertEqual(code, 2)
        self.assertIn("-R", err)

    def test_http_error_uses_fixed_text_and_never_echoes_response_or_token(self) -> None:
        Handler.status = 404
        Handler.body = f'{{"message": "leak {TOKEN}"}}'.encode()
        code, out, err = self.run_main("-R", "owner/repo", self.write("shot.png"))
        self.assertEqual(code, 1)
        self.assertIn("HTTP 404 (unknown repository, or this account cannot push to it)", err)
        self.assertNotIn(TOKEN, out + err)
        self.assertNotIn("leak", out + err)

    def test_redirect_is_refused_without_following(self) -> None:
        Handler.status = 302
        Handler.location = f"{self.base}/elsewhere"
        code, _, err = self.run_main("-R", "owner/repo", self.write("shot.png"))
        self.assertEqual(code, 1)
        self.assertIn("HTTP 302", err)
        self.assertEqual([request["path"] for request in Handler.requests], ["/assets"])

    def test_non_json_response_fails_cleanly(self) -> None:
        Handler.status = 200
        Handler.content_type = "text/html"
        Handler.body = b"<html>sign in</html>"
        code, _, err = self.run_main("-R", "owner/repo", self.write("shot.png"))
        self.assertEqual(code, 1)
        self.assertIn("not JSON", err)

    def test_attachment_url_must_be_on_github(self) -> None:
        Handler.body = b'{"url": "https://example.com/x"}'
        code, _, err = self.run_main("-R", "owner/repo", self.write("shot.png"))
        self.assertEqual(code, 1)
        self.assertIn("no attachment URL", err)

    def test_timeout_fails_cleanly(self) -> None:
        with patch.object(gh_upload.OPENER, "open", side_effect=TimeoutError):
            code, _, err = self.run_main("-R", "owner/repo", self.write("shot.png"))
        self.assertEqual(code, 1)
        self.assertIn("timed out", err)

    def test_invalid_second_file_uploads_nothing(self) -> None:
        code, _, err = self.run_main(
            "-R", "owner/repo", self.write("ok.png"), self.write("notes.pdf")
        )
        self.assertEqual(code, 1)
        self.assertIn("unsupported type", err)
        self.assertEqual(Handler.requests, [])

    def test_missing_file_uploads_nothing(self) -> None:
        code, _, err = self.run_main("-R", "owner/repo", self.write("ok.png"), "missing.png")
        self.assertEqual(code, 1)
        self.assertIn("missing.png: cannot read file", err)
        self.assertEqual(Handler.requests, [])

    def test_repository_must_be_owner_and_name(self) -> None:
        code, _, err = self.run_main("-R", "owner/repo/pulls/1", self.write("shot.png"))
        self.assertEqual(code, 2)
        self.assertIn("OWNER/REPO", err)
        self.assertEqual(Handler.requests, [])

    def test_truncated_response_fails_cleanly(self) -> None:
        with patch.object(gh_upload.json, "load", side_effect=http.client.IncompleteRead(b"")):
            code, _, err = self.run_main("-R", "owner/repo", self.write("shot.png"))
        self.assertEqual(code, 1)
        self.assertIn("connection dropped", err)

    def test_symlink_is_refused(self) -> None:
        secret = self.write("secret.txt", b"private")
        link = self.dir / "demo.png"
        link.symlink_to(secret)
        code, out, err = self.run_main("-R", "owner/repo", str(link))
        self.assertEqual(code, 1)
        self.assertIn("demo.png: cannot read file", err)
        self.assertNotIn("private", out + err)
        self.assertEqual(Handler.requests, [])

    def test_empty_file_uploads_nothing(self) -> None:
        code, _, err = self.run_main(
            "-R", "owner/repo", self.write("ok.png"), self.write("empty.mp4", b"")
        )
        self.assertEqual(code, 1)
        self.assertIn("empty.mp4: file is empty", err)
        self.assertEqual(Handler.requests, [])


if __name__ == "__main__":
    unittest.main()
