import io
import json
import sys
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from free_api_doctor.cli import main
from free_api_doctor.core import (Provider, check_provider, classify,
                                  providers_from_config, providers_from_env,
                                  render_json, render_markdown, render_table)


class FakeResp:
    def __init__(self, payload):
        self.status = 200
        self._body = json.dumps(payload).encode()

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_urlopen(req, timeout=None):
    if req.full_url.endswith("/models"):
        return FakeResp({"data": [{"id": "model-a"}, {"id": "model-b"}]})
    return FakeResp({"choices": [{"message": {"content": "pong"}}]})


def test_check_ok():
    with mock.patch("free_api_doctor.core.urllib.request.urlopen", fake_urlopen):
        r = check_provider(Provider("x", "https://x.test/v1", api_key="secret"))
    assert r.ok and r.chat_ok and r.model_count == 2 and r.model_used == "model-a"
    assert "secret" not in render_json([r]) and "secret" not in render_table([r])


def test_auth_error_classified():
    def boom(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 401, "no", {}, io.BytesIO(b"bad key"))
    with mock.patch("free_api_doctor.core.urllib.request.urlopen", boom):
        r = check_provider(Provider("x", "https://x.test/v1"))
    assert not r.ok and r.error_class == "auth"


def test_rate_limit_and_server_classes():
    assert classify(429) == "rate_limit"
    assert classify(503) == "server"
    assert classify(None, TimeoutError("timed out")) == "timeout"


def test_env_presets():
    provs = providers_from_env({"GROQ_API_KEY": "k1", "OPENROUTER_API_KEY": "k2"})
    assert [p.name for p in provs] == ["openrouter", "groq"] or len(provs) == 2
    assert all(p.api_key for p in provs)


def test_config_json(tmp_path=None):
    import tempfile, os
    cfg = {"providers": [{"name": "mine", "base_url": "https://m.test/v1",
                          "api_key_env": "MY_KEY", "model": "m1"}]}
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(cfg, f)
        path = f.name
    try:
        provs = providers_from_config(path, env={"MY_KEY": "abc"})
        assert provs[0].name == "mine" and provs[0].api_key == "abc" and provs[0].model == "m1"
    finally:
        os.unlink(path)


def test_renderers_and_cli_no_providers(capsys=None):
    with mock.patch("free_api_doctor.core.urllib.request.urlopen", fake_urlopen):
        r = check_provider(Provider("x", "https://x.test/v1"))
    assert "1/1 providers working" in render_table([r])
    assert "| x |" in render_markdown([r])
    assert json.loads(render_json([r]))["ok"] == 1
    with mock.patch.dict("os.environ", {}, clear=True):
        assert main([]) == 2


def test_load_env_file(tmp_path=None):
    import os, tempfile
    from free_api_doctor.core import load_env_file
    content = (
        "# comment\n"
        "GROQ_API_KEY=fake-groq-key\n"
        "export OPENROUTER_API_KEY='fake-or-key'\n"
        'MISTRAL_API_KEY="fake-mistral-key"\n'
        "CEREBRAS_API_KEY=fake-cerebras-key # trailing comment\n"
        "EMPTY=\n"
        "not a valid line\n"
        "EVIL=$(echo hacked)\n"
    )
    with tempfile.NamedTemporaryFile("w", suffix=".env", delete=False) as f:
        f.write(content)
        path = f.name
    try:
        env = load_env_file(path)
    finally:
        os.unlink(path)
    assert env["GROQ_API_KEY"] == "fake-groq-key"
    assert env["OPENROUTER_API_KEY"] == "fake-or-key"
    assert env["MISTRAL_API_KEY"] == "fake-mistral-key"
    assert env["CEREBRAS_API_KEY"] == "fake-cerebras-key"
    assert env["EMPTY"] == ""
    assert env["EVIL"] == "$(echo hacked)"  # literal, never executed/expanded
    provs = providers_from_env(env)
    assert {p.name for p in provs} == {"groq", "openrouter", "mistral", "cerebras"}


def test_cli_env_file_real_env_wins(capsys=None):
    import os, tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".env", delete=False) as f:
        f.write("GROQ_API_KEY=fake-from-file\n")
        path = f.name
    seen = {}
    def capture(req, timeout=None):
        seen["auth"] = req.headers.get("Authorization", "")
        return fake_urlopen(req, timeout)
    try:
        with mock.patch.dict("os.environ", {"GROQ_API_KEY": "fake-from-real-env"}, clear=True), \
             mock.patch("free_api_doctor.core.urllib.request.urlopen", capture):
            assert main(["--env-file", path]) == 0
        assert seen["auth"] == "Bearer fake-from-real-env"
        assert main(["--env-file", "/nonexistent/.env"]) == 2
    finally:
        os.unlink(path)
