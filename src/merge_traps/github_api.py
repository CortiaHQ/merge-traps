"""Small helper for reading JSON from the GitHub API."""

import io
import json
import urllib.error
import urllib.request


def _default_fetch(url, headers):
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request) as response:
        return response.status, response.read()


def get_json(path: str, token: str | None, fetch=None):
    """GET a GitHub API path, returning None if it does not exist."""
    url = "https://api.github.com/" + path.lstrip("/")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    request_fetch = fetch if fetch is not None else _default_fetch

    try:
        status, body = request_fetch(url, headers)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise

    if status == 404:
        return None
    if status >= 400:
        raise urllib.error.HTTPError(
            url, status, f"HTTP {status}", None, io.BytesIO(body)
        )
    return json.loads(body)
