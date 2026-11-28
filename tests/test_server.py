import json
import os
import urllib.error
import urllib.request

import pytest

from fusion_blocks.server import BlocksServer, MethodNotFound, RemoteCallError

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "FusionBlocks", "web")


def fake_dispatch(method, params):
    if method == "echo":
        return params
    if method == "boom":
        raise ValueError("kaboom")
    if method == "remote":
        raise RemoteCallError("No document is open", "trace...", "BridgeError")
    if method == "needs_arg":
        raise TypeError("missing argument: setup_index")
    raise MethodNotFound(method)


@pytest.fixture
def server():
    s = BlocksServer(fake_dispatch, STATIC, token="secret-token")
    s.start()
    yield s
    s.stop()


def post(server, method, body=b"{}", token="secret-token", host=None):
    req = urllib.request.Request(server.base_url + "/api/" + method, data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    if token is not None:
        req.add_header("X-Blocks-Token", token)
    if host is not None:
        req.add_header("Host", host)
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, json.loads(res.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def get(server, path, host=None):
    req = urllib.request.Request(server.base_url + path)
    if host is not None:
        req.add_header("Host", host)
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, res.headers.get("Content-Type"), res.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type"), e.read()


def test_url_contains_token(server):
    assert server.url.startswith("http://127.0.0.1:")
    assert server.url.endswith("/?token=secret-token")


def test_generated_token_is_random():
    a = BlocksServer(fake_dispatch, STATIC)
    b = BlocksServer(fake_dispatch, STATIC)
    assert a.token != b.token and len(a.token) >= 24


def test_api_call_roundtrip(server):
    status, data = post(server, "echo", json.dumps({"a": 1}).encode())
    assert status == 200
    assert data == {"ok": True, "result": {"a": 1}}


def test_missing_token_rejected(server):
    status, data = post(server, "echo", token=None)
    assert status == 401 and data["ok"] is False


def test_wrong_token_rejected(server):
    status, _ = post(server, "echo", token="nope")
    assert status == 401


def test_bad_host_rejected(server):
    status, data = post(server, "echo", host="evil.example.com")
    assert status == 403
    status, _, _ = get(server, "/", host="evil.example.com")
    assert status == 403


def test_localhost_host_allowed(server):
    status, _ = post(server, "echo", host="localhost:{}".format(server.port))
    assert status == 200


def test_unknown_method(server):
    status, data = post(server, "nope")
    assert status == 404 and data["error"]["type"] == "MethodNotFound"


def test_exception_reported(server):
    status, data = post(server, "boom")
    assert status == 500
    assert data["error"]["type"] == "ValueError"
    assert "kaboom" in data["error"]["message"]
    assert "Traceback" in data["error"]["trace"]


def test_remote_error_keeps_type(server):
    status, data = post(server, "remote")
    assert status == 500
    assert data["error"]["type"] == "BridgeError"
    assert data["error"]["message"] == "No document is open"


def test_type_error_is_bad_params(server):
    status, data = post(server, "needs_arg")
    assert status == 400 and data["error"]["type"] == "BadParams"


def test_invalid_json(server):
    status, data = post(server, "echo", body=b"{not json")
    assert status == 400


def test_non_object_body(server):
    status, _ = post(server, "echo", body=b"[1, 2]")
    assert status == 400


def test_get_on_api_not_allowed(server):
    status, _, _ = get(server, "/api/echo")
    assert status == 405


def test_serves_index(server):
    status, ctype, body = get(server, "/")
    assert status == 200 and ctype.startswith("text/html")
    assert b"Toolpath Blocks" in body


def test_serves_static_assets(server):
    status, ctype, _ = get(server, "/editor.js")
    assert status == 200 and "javascript" in ctype
    status, ctype, _ = get(server, "/inspect.js")
    assert status == 200 and "javascript" in ctype


def test_path_traversal_blocked(server):
    assert server.static_path("/../FusionBlocks.py") is None
    assert server.static_path("/../../tests/conftest.py") is None
    status, _, _ = get(server, "/missing.txt")
    assert status == 404


def test_nan_in_result_is_valid_json():
    s = BlocksServer(lambda m, p: {"v": float("nan"), "l": [float("inf"), 1.0]}, STATIC, token="t")
    s.start()
    try:
        status, data = post(s, "x", token="t")
        assert status == 200 and data["result"] == {"v": None, "l": [None, 1.0]}
    finally:
        s.stop()
