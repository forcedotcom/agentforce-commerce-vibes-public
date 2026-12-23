"""Offline tests. All HTTP requests are intercepted before opening a connection."""
from contextlib import redirect_stdout, redirect_stderr
from io import BytesIO, StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import verify_oidc as probe

ENV = {"ACTIONS_ID_TOKEN_REQUEST_URL": "https://pipelines.actions.githubusercontent.com/id?x=1",
       "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "mock-runner-secret"}
JWT = "mock-identity-secret"
TEMP = "mock-temporary-secret"


def reply(data):
    return BytesIO(json.dumps(data).encode())


class Verify(unittest.TestCase):
    def test_only_identity_and_exchange(self):
        for store, field in (("vscode", "credential"), ("openvsx", "value")):
            with self.subTest(store=store), patch.object(probe, "build_opener") as opener:
                send = opener.return_value.open
                send.side_effect = [reply({"value": JWT}), reply({field: TEMP})]
                log = StringIO()
                with redirect_stdout(log), redirect_stderr(log):
                    self.assertIsNone(probe.verify(store, ENV))
                self.assertEqual(log.getvalue(), "")
                first, second = [c.args[0] for c in send.call_args_list]
                self.assertEqual(first.get_method(), "GET")
                self.assertEqual(first.get_header("Authorization"), "Bearer mock-runner-secret")
                audience = "marketplace.visualstudio.com" if store == "vscode" else "https://open-vsx.org"
                self.assertEqual(parse_qs(urlsplit(first.full_url).query), {"x": ["1"], "audience": [audience]})
                self.assertEqual(second.get_method(), "POST")
                if store == "vscode":
                    self.assertEqual(second.full_url, "https://marketplace.visualstudio.com/_apis/gallery/token?api-version=7.2-preview.1")
                    self.assertEqual(second.get_header("Authorization"), "FederatedToken " + JWT)
                    self.assertEqual(json.loads(second.data), {"publisherName": "salesforce"})
                else:
                    self.assertEqual(second.full_url, "https://open-vsx.org/api/-/trusted-publishing/token")
                    self.assertEqual(json.loads(second.data), {"namespace": "salesforce",
                                     "extension": "salesforce-commerce-vibes", "token": JWT})

    def test_no_exchange_without_identity(self):
        with patch.object(probe, "build_opener") as opener:
            for env in ({}, dict(ENV, ACTIONS_ID_TOKEN_REQUEST_URL="https://example.org")):
                with self.assertRaises(SystemExit):
                    probe.verify("vscode", env)
            opener.assert_not_called()
            opener.return_value.open.return_value = reply({})
            with self.assertRaises(SystemExit):
                probe.verify("openvsx", ENV)
            opener.return_value.open.assert_called_once()

    def test_fail_closed_and_redact(self):
        for store in ("vscode", "openvsx"):
            for failure in [HTTPError(JWT, code, TEMP, {}, None) for code in (302, 401, 403, 500)] + [
                TimeoutError(TEMP), BytesIO(TEMP.encode()), reply({}), reply({"error": TEMP, "value": JWT})
            ]:
                with self.subTest(store=store), patch.object(probe, "build_opener") as opener:
                    opener.return_value.open.side_effect = [reply({"value": JWT}), failure]
                    log = StringIO()
                    with redirect_stdout(log), redirect_stderr(log), self.assertRaises(SystemExit) as caught:
                        probe.verify(store, ENV)
                    self.assertNotIn("secret", log.getvalue() + str(caught.exception))
                    self.assertEqual(opener.return_value.open.call_count, 2)
                    self.assertIsInstance(opener.call_args.args[0], probe.NoRedirect)
        self.assertIsNone(probe.NoRedirect().redirect_request())

    def test_mutually_exclusive_jobs(self):
        for store in ("vscode", "openvsx"):
            path = Path(__file__).resolve().parents[1] / "workflows" / f"publish-{store}.yml"
            text = path.read_text()
            check = text.split("\n  verify-oidc:\n")[1].split("\n  preview:\n")[0]
            self.assertIn("if: github.event_name == 'workflow_dispatch' && inputs.verify-oidc", check)
            self.assertIn("environment: publish", check)
            self.assertIn("id-token: write", check)
            self.assertIn("refs/heads/main", check)
            self.assertIn("verify_oidc.py " + store, check)
            self.assertNotRegex(check, r"npx|\.vsix|gh release|contents: write")
            self.assertIn("github.event_name == 'repository_dispatch'", text.split("\n  preview:\n")[1])
            self.assertIn("if: github.event_name == 'workflow_dispatch' && !inputs.verify-oidc",
                          text.split("\n  publish:\n")[1])


if __name__ == "__main__":
    unittest.main()
