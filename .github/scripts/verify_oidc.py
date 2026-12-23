"""Verify the same token exchanges as vsce and ovsx. Never upload or log credentials."""
import json
import os
import sys
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

MARKET = "marketplace.visualstudio.com"
OPEN = "https://open-vsx.org"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request(stage, url, headers, body, field):
    try:
        req = Request(url, headers={"Accept": "application/json", **headers})
        if body is not None:
            req.add_header("Content-Type", "application/json")
            req.data = json.dumps(body).encode()
        with build_opener(NoRedirect()).open(req, timeout=30) as response:
            data = json.load(response)
        if isinstance(data, dict) and not data.get("error"):
            value = data.get(field)
            if isinstance(value, str) and value.strip():
                return value
    except HTTPError as error:
        raise SystemExit(f"{stage}: HTTP {error.code}") from None
    except (OSError, ValueError, EOFError):
        raise SystemExit(f"{stage}: request or JSON decoding failed") from None
    raise SystemExit(f"{stage}: missing or invalid credential")


def verify(store, env):
    if store not in ("vscode", "openvsx"):
        raise SystemExit("Unknown marketplace")
    url = urlsplit(env.get("ACTIONS_ID_TOKEN_REQUEST_URL", ""))
    bearer = env.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if not bearer or url.scheme != "https" or not (url.hostname or "").endswith(".actions.githubusercontent.com"):
        raise SystemExit("Missing or unexpected GitHub Actions OIDC endpoint")
    query = dict(parse_qsl(url.query, keep_blank_values=True))
    query["audience"] = MARKET if store == "vscode" else OPEN
    token = request("GitHub OIDC", url._replace(query=urlencode(query)).geturl(),
                    {"Authorization": f"Bearer {bearer}"}, None, "value")
    if store == "vscode":
        request("VS Code Marketplace", f"https://{MARKET}/_apis/gallery/token?api-version=7.2-preview.1",
                {"Authorization": f"FederatedToken {token}", "User-Agent": "vsce"},
                {"publisherName": "salesforce"}, "credential")
    else:
        request("Open VSX", OPEN + "/api/-/trusted-publishing/token", {},
                {"namespace": "salesforce", "extension": "salesforce-commerce-vibes", "token": token}, "value")


if __name__ == "__main__":
    try:
        verify(sys.argv[1], os.environ)
    except Exception:
        # Never expose request URLs, headers, response bodies or exception details.
        raise SystemExit("OIDC verification failed") from None
    print("OIDC exchange succeeded. Credential discarded. No package uploaded.")
