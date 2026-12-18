"""Local development server for FogSafe.

Serves the static frontend (when present) and routes API requests directly into
`road_handler.lambda_handler`, using an in-memory DynamoDB/SNS shim by default
so the full application runs locally without an AWS deployment.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import sys
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

BACKEND_DIR = Path(__file__).resolve().parent
SRC_DIR = BACKEND_DIR / "src"
FRONTEND_DIR = BACKEND_DIR.parent / "frontend"

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import road_common  # noqa: E402
import road_handler  # noqa: E402


class LocalConditionalCheckFailed(Exception):
    """Raised when an in-memory DynamoDB conditional update fails."""


class InMemoryTable:
    """Minimal thread-safe-enough in-memory stand-in for a boto3 DynamoDB Table."""

    def __init__(self, key_field: str):
        self.key_field = key_field
        self.items: dict[str, dict] = {}
        self.meta = SimpleNamespace(
            client=SimpleNamespace(
                exceptions=SimpleNamespace(ConditionalCheckFailedException=LocalConditionalCheckFailed)
            )
        )

    def get_item(self, Key: dict, **_kwargs) -> dict:
        item = self.items.get(Key[self.key_field])
        return {"Item": json.loads(json.dumps(item, default=float))} if item is not None else {}

    def put_item(self, Item: dict) -> dict:
        stored = json.loads(json.dumps(Item, default=float))
        self.items[stored[self.key_field]] = stored
        return {"ResponseMetadata": {"HTTPStatusCode": 200}}

    def update_item(
        self,
        Key: dict,
        UpdateExpression: str,
        ExpressionAttributeValues: dict,
        ExpressionAttributeNames: dict | None = None,
        ConditionExpression: str | None = None,
    ) -> dict:
        key_value = Key[self.key_field]
        existing = self.items.get(key_value)
        names = ExpressionAttributeNames or {}

        if ConditionExpression and not self._matches_condition(existing, ConditionExpression, names, ExpressionAttributeValues):
            raise LocalConditionalCheckFailed("Conditional check failed")

        record = dict(existing) if existing is not None else {self.key_field: key_value}
        if UpdateExpression.startswith("SET "):
            for assignment in UpdateExpression[4:].split(","):
                lhs, rhs = (part.strip() for part in assignment.split("=", 1))
                field = names.get(lhs, lhs)
                record[field] = json.loads(json.dumps(ExpressionAttributeValues[rhs], default=float))
        self.items[key_value] = record
        return {"ResponseMetadata": {"HTTPStatusCode": 200}}

    @staticmethod
    def _matches_condition(existing: dict | None, condition: str, names: dict, values: dict) -> bool:
        if "attribute_not_exists" in condition and existing is None:
            return True
        if existing is None:
            return False
        if "#state = :pending AND lease_until < :now" in condition:
            state_field = names.get("#state", "status")
            return existing.get(state_field) == values[":pending"] and existing.get("lease_until", 0) < values[":now"]
        return True


class InMemorySnsClient:
    """Minimal SNS stand-in that logs advisories locally."""

    def __init__(self):
        self.published: list[dict] = []

    def publish(self, TopicArn: str, Subject: str, Message: str) -> dict:
        message_id = uuid4().hex
        entry = {"TopicArn": TopicArn, "Subject": Subject, "Message": Message, "MessageId": message_id}
        self.published.append(entry)
        print(f"[SNS LOCAL] {Subject}: {Message}", flush=True)
        return {"MessageId": message_id}


class LocalStore:
    """Holds in-memory tables and SNS client for local FogSafe execution."""

    def __init__(self):
        self.tables = {
            "ROAD_WEATHER_TABLE": InMemoryTable("location_id"),
            "ROAD_JOURNEYS_TABLE": InMemoryTable("journey_id"),
            "ROAD_ALERTS_TABLE": InMemoryTable("alert_id"),
        }
        self.sns = InMemorySnsClient()

    def table(self, environment_key: str) -> InMemoryTable:
        if environment_key not in self.tables:
            raise KeyError(f"Unknown local table key: {environment_key}")
        return self.tables[environment_key]


def install_local_aws_shim(store: LocalStore | None = None) -> LocalStore:
    """Configure `road_handler` and `road_common` to use in-memory AWS stand-ins."""
    active_store = store or LocalStore()
    os.environ.setdefault("FOG_ALERTS_TOPIC_ARN", "arn:aws:sns:local:000000000000:fogsafe-local")
    road_common.table = active_store.table
    road_handler.table = active_store.table

    original_client = road_handler.boto3.client

    def local_client(service_name: str, *args, **kwargs):
        if service_name == "sns":
            return active_store.sns
        return original_client(service_name, *args, **kwargs)

    road_handler.boto3.client = local_client
    return active_store


def build_api_event(method: str, path: str, query: str, body: str) -> dict | None:
    """Translate an HTTP request into an API Gateway HTTP API v2 event for `lambda_handler`."""
    static_routes = {
        ("GET", "/weather"): "GET /weather",
        ("GET", "/forecast"): "GET /forecast",
        ("POST", "/routes/analyze"): "POST /routes/analyze",
        ("POST", "/routes/compare"): "POST /routes/compare",
        ("POST", "/journeys"): "POST /journeys",
    }
    params = {key: values[-1] for key, values in parse_qs(query, keep_blank_values=True).items() if values}
    route_key = static_routes.get((method, path))
    path_params: dict[str, str] = {}

    if route_key is None:
        match = re.fullmatch(r"/journeys/([^/]+)(/position)?", path)
        if not match:
            return None
        journey_id, suffix = match.group(1), match.group(2)
        if method == "GET" and suffix is None:
            route_key = "GET /journeys/{journey_id}"
            path_params = {"journey_id": journey_id}
        elif method == "POST" and suffix == "/position":
            route_key = "POST /journeys/{journey_id}/position"
            path_params = {"journey_id": journey_id}
        else:
            return None

    return {
        "routeKey": route_key,
        "queryStringParameters": params,
        "pathParameters": path_params,
        "body": body,
        "isBase64Encoded": False,
    }


def resolve_frontend_file(url_path: str, frontend_dir: Path = FRONTEND_DIR) -> Path | None:
    """Resolve a static asset path inside `frontend_dir`, blocking directory traversal."""
    if not frontend_dir.is_dir():
        return None
    relative = "index.html" if url_path in ("", "/") else url_path.lstrip("/")
    root = frontend_dir.resolve()
    candidate = (root / relative).resolve()
    if candidate != root and root not in candidate.parents:
        return None
    return candidate if candidate.is_file() else None


class FogSafeRequestHandler(BaseHTTPRequestHandler):
    """HTTP handler serving API endpoints via `lambda_handler` and static frontend files."""

    frontend_dir = FRONTEND_DIR

    def do_GET(self) -> None:
        self._handle("GET")

    def do_POST(self) -> None:
        self._handle("POST")

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "content-type")
        self.end_headers()

    def _handle(self, method: str) -> None:
        parsed = urlparse(self.path)
        if method == "GET" and parsed.path == "/health":
            self._send_json(HTTPStatus.OK, {"status": "ok", "mode": "local"})
            return

        length = int(self.headers.get("Content-Length", "0") or "0")
        body = self.rfile.read(length).decode("utf-8") if length > 0 else ""
        event = build_api_event(method, parsed.path, parsed.query, body)
        if event is not None:
            result = road_handler.lambda_handler(event, None)
            self._send_raw(
                result.get("statusCode", 500),
                result.get("body", "{}"),
                result.get("headers", {}).get("content-type", "application/json"),
            )
            return

        if method == "GET":
            asset = resolve_frontend_file(parsed.path, self.frontend_dir)
            if asset is not None:
                mime, _ = mimetypes.guess_type(str(asset))
                payload = asset.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", mime or "application/octet-stream")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(payload)
                return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def _send_json(self, status: int, data: dict) -> None:
        self._send_raw(status, json.dumps(data), "application/json")

    def _send_raw(self, status: int, body: str, content_type: str) -> None:
        encoded = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, format: str, *args) -> None:
        print(f"[HTTP] {self.address_string()} - {format % args}", flush=True)


def run_server(host: str = "127.0.0.1", port: int = 8000, use_aws: bool = False) -> None:
    """Start the local FogSafe HTTP server."""
    if not use_aws:
        install_local_aws_shim()
    server = ThreadingHTTPServer((host, port), FogSafeRequestHandler)
    mode = "AWS" if use_aws else "in-memory local store"
    print(f"FogSafe local server listening on http://{host}:{port} ({mode})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping FogSafe local server.", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run FogSafe locally for development and demo.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--aws", action="store_true", help="Use real AWS DynamoDB/SNS tables from env vars.")
    arguments = parser.parse_args()
    run_server(host=arguments.host, port=arguments.port, use_aws=arguments.aws)
