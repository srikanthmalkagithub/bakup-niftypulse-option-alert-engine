"""Generate fresh Kite access token.

Manual mode:
  python scripts/refresh_token.py --request-token <TOKEN> --write-env

Auto mode (recommended):
  python scripts/refresh_token.py --auto --write-env

Auto mode expects your Kite app Redirect URL to be set to:
  http://127.0.0.1:8765/
"""

from __future__ import annotations

import argparse
import os
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from dotenv import load_dotenv
from kiteconnect import KiteConnect


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Refresh Kite access token")
    parser.add_argument("--request-token", default=None, help="Request token from Zerodha redirect URL")
    parser.add_argument("--auto", action="store_true", help="Auto-capture request_token using local callback")
    parser.add_argument("--host", default="127.0.0.1", help="Local callback host (auto mode)")
    parser.add_argument("--port", type=int, default=8765, help="Local callback port (auto mode)")
    parser.add_argument("--timeout", type=int, default=240, help="Auto mode timeout in seconds")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser in auto mode")
    parser.add_argument("--api-key", default=None, help="Override KITE_API_KEY from env")
    parser.add_argument("--api-secret", default=None, help="Override KITE_API_SECRET from env")
    parser.add_argument("--env-file", default=".env", help="Path to env file (default: .env)")
    parser.add_argument("--write-env", action="store_true", help="Write generated access token into env file")
    args = parser.parse_args()

    if not args.auto and not args.request_token:
        parser.error("Provide --request-token or use --auto")

    return args


def required_env(name: str, value: str | None) -> str:
    if value and value.strip():
        return value.strip()
    raise ValueError(f"Missing required value for {name}")


def upsert_env_value(env_file: Path, key: str, value: str) -> None:
    lines: list[str] = []
    if env_file.exists():
        lines = env_file.read_text(encoding="utf-8").splitlines()

    found = False
    for idx, line in enumerate(lines):
        if line.startswith(f"{key}="):
            lines[idx] = f"{key}={value}"
            found = True
            break

    if not found:
        lines.append(f"{key}={value}")

    env_file.write_text("\n".join(lines) + "\n", encoding="utf-8")


def capture_request_token(kite: KiteConnect, host: str, port: int, timeout: int, open_browser: bool) -> str:
    token_box: dict[str, str] = {}
    done = threading.Event()

    class CallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            params = parse_qs(parsed.query)
            request_token = params.get("request_token", [None])[0]
            status = params.get("status", [None])[0]

            if request_token:
                token_box["request_token"] = request_token
                message = "Login successful. You can close this tab and return to terminal."
            else:
                message = "Request token not found. Check redirect URL configuration and try again."

            if status and status != "success":
                message = f"Login status: {status}. Please retry."

            body = f"<html><body><h3>{message}</h3></body></html>".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            done.set()

        def log_message(self, format: str, *args: object) -> None:  # noqa: A003
            return

    server = HTTPServer((host, port), CallbackHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    login_url = kite.login_url()
    print("Open this URL and complete login:")
    print(login_url)
    print(f"Waiting for callback on http://{host}:{port}/ (timeout {timeout}s)")

    if open_browser:
        webbrowser.open(login_url, new=2)

    done.wait(timeout=timeout)
    server.shutdown()
    server.server_close()

    token = token_box.get("request_token")
    if not token:
        raise TimeoutError(
            "Could not auto-capture request_token. Ensure Kite Redirect URL is "
            f"http://{host}:{port}/ and retry."
        )

    return token


def main() -> None:
    args = parse_args()
    load_dotenv(dotenv_path=args.env_file)

    api_key = args.api_key or required_env("KITE_API_KEY", os.getenv("KITE_API_KEY"))
    api_secret = args.api_secret or required_env("KITE_API_SECRET", os.getenv("KITE_API_SECRET"))

    kite = KiteConnect(api_key=api_key)

    request_token = args.request_token
    if args.auto:
        request_token = capture_request_token(
            kite=kite,
            host=args.host,
            port=args.port,
            timeout=args.timeout,
            open_browser=not args.no_browser,
        )

    data = kite.generate_session(required_env("request_token", request_token), api_secret=api_secret)
    access_token = data["access_token"]

    print("access_token:", access_token)

    if args.write_env:
        env_path = Path(args.env_file)
        upsert_env_value(env_path, "KITE_ACCESS_TOKEN", access_token)
        print(f"Updated {env_path} with KITE_ACCESS_TOKEN")


if __name__ == "__main__":
    main()
