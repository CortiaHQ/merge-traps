from __future__ import annotations

from urllib.error import HTTPError

import merge_traps.github_api as github_api


def _http_error(code: int = 404) -> HTTPError:
    return HTTPError(
        url="https://api.github.com/repos/example/repo",
        code=code,
        msg="Not Found",
        hdrs=None,
        fp=None,
    )


def test_get_json_sends_authorization_header_only_when_token_supplied() -> None:
    captured = {}

    def fake_fetch(url, headers):
        captured["url"] = url
        captured["headers"] = headers
        return 200, b'{"ok": true}'

    result = github_api.get_json(
        "/repos/example/repo", token="secret", fetch=fake_fetch
    )
    assert result == {"ok": True}
    assert captured["url"] == "https://api.github.com/repos/example/repo"
    assert captured["headers"].get("Authorization") == "Bearer secret"

    captured.clear()

    result = github_api.get_json("/repos/example/repo", token=None, fetch=fake_fetch)
    assert result == {"ok": True}
    assert captured["url"] == "https://api.github.com/repos/example/repo"
    assert "Authorization" not in captured["headers"]


def test_get_json_returns_none_for_404() -> None:
    def fake_fetch(url, headers):
        raise _http_error(404)

    assert (
        github_api.get_json("/repos/example/repo", token=None, fetch=fake_fetch) is None
    )
