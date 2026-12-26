"""Wiring and runner for the request_handler example.

Run with:
    uv run python -m examples.software_execution.request_handler
"""

import json
import os
from pathlib import Path

from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from examples.software_execution.request_handler.knots import (
    audit_log,
    authenticate,
    authorise,
    fetch_account,
    fetch_user,
    parse_request,
    process,
    send_notification,
    validate_body,
)


class RequestHandlerExample:
    """Builds and runs the example tapestry."""

    @staticmethod
    def build_tapestry() -> Tapestry:
        with Tapestry() as t:
            raw_body = Parameter("raw_body", str, _config=KnotConfig(id="raw_body"))
            hdrs = Parameter("headers_json", str, _config=KnotConfig(id="headers_json"))
            scope = Parameter("required_scope", str, _config=KnotConfig(id="scope"))

            req = parse_request(
                raw_body=raw_body, headers_json=hdrs, _config=KnotConfig(id="parse")
            )
            auth = authenticate(request=req, _config=KnotConfig(id="auth"))
            authz = authorise(auth=auth, required_scope=scope, _config=KnotConfig(id="authz"))
            body = validate_body(request=req, auth=authz, _config=KnotConfig(id="validate"))
            user = fetch_user(auth=authz, _config=KnotConfig(id="fetch_user"))
            acct = fetch_account(auth=authz, _config=KnotConfig(id="fetch_account"))
            resp = process(body=body, user=user, account=acct, _config=KnotConfig(id="process"))
            audit_log(request=req, response=resp, _config=KnotConfig(id="audit"))
            send_notification(user=user, response=resp, _config=KnotConfig(id="notify"))
        return t

    @staticmethod
    async def main() -> None:
        from pirn.backends.sqlite.sqlite_history import SQLiteHistory

        history = SQLiteHistory(path=str(Path(__file__).resolve().parents[2] / "pirn.db"))

        t = RequestHandlerExample.build_tapestry()

        print("=== Successful request ===")
        result = await t.run(
            RunRequest(
                parameters={
                    "raw_body": json.dumps({"action": "summarise", "text": "Hello"}),
                    "headers_json": json.dumps(
                        {
                            "Authorization": f"Bearer {os.environ.get('DEMO_TOKEN', '<set DEMO_TOKEN>')}"
                        }
                    ),
                    "required_scope": "write",
                }
            )
        )
        await history.record_run(result)
        for rec in result.lineage:
            icon = "✓" if rec.outcome == "ok" else ("-" if rec.outcome == "skipped" else "✗")
            print(f"  {icon} {rec.knot_id:<20} {rec.outcome}")

        print("\n=== Auth failure (no token) ===")
        result2 = await t.run(
            RunRequest(
                parameters={
                    "raw_body": json.dumps({"action": "summarise"}),
                    "headers_json": json.dumps({}),
                    "required_scope": "write",
                }
            )
        )
        await history.record_run(result2)
        for rec in result2.lineage:
            icon = "✓" if rec.outcome == "ok" else ("-" if rec.outcome == "skipped" else "✗")
            print(f"  {icon} {rec.knot_id:<20} {rec.outcome}")
