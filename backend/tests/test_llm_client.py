"""统一 LLM 传输层回归：SSRF 前置校验、按错误类别重试、熔断快速失败与错误分类。"""

import httpx
import pytest

from backend.app.core.llm_client import LLMError, parse_retry_delays, post_json, reset_circuit_breaker

ENDPOINT = "http://localhost:11434/v1/chat/completions"


@pytest.fixture(autouse=True)
def _clean_breaker():
    """每个用例前后清空熔断状态，避免用例间互相污染。"""
    reset_circuit_breaker()
    yield
    reset_circuit_breaker()


def _ok_response(payload: dict) -> httpx.Response:
    return httpx.Response(200, json=payload, request=httpx.Request("POST", ENDPOINT))


def _status_response(status: int) -> httpx.Response:
    return httpx.Response(status, request=httpx.Request("POST", ENDPOINT))


def _post_json(**overrides):
    kwargs = dict(
        url=ENDPOINT,
        headers={"Content-Type": "application/json"},
        payload={"model": "unit-model", "messages": []},
        timeout=5,
        allow_private=True,
        label="单测",
        model="unit-model",
    )
    kwargs.update(overrides)
    return post_json(**kwargs)


def test_post_json_retries_transient_5xx_then_succeeds(monkeypatch) -> None:
    """限流/5xx 属瞬时故障：按退避序列重试一次后成功返回。"""
    calls = {"count": 0}

    def fake_post(url, **_kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            return _status_response(503)
        return _ok_response({
            "choices": [{"message": {"content": "ok"}}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 3},
        })

    monkeypatch.setattr("backend.app.core.llm_client.httpx.post", fake_post)

    response = _post_json(retry_delays=(0.0,))

    assert calls["count"] == 2
    assert response.json()["choices"][0]["message"]["content"] == "ok"


def test_post_json_does_not_retry_client_errors(monkeypatch) -> None:
    """401/403 等客户端错误不可重试：立即失败且只发起一次请求。"""
    calls = {"count": 0}

    def fake_post(url, **_kwargs):
        calls["count"] += 1
        return _status_response(401)

    monkeypatch.setattr("backend.app.core.llm_client.httpx.post", fake_post)

    with pytest.raises(LLMError) as exc_info:
        _post_json(retry_delays=(0.0, 0.0))

    assert exc_info.value.error_type == "http_4xx"
    assert exc_info.value.status_code == 401
    assert calls["count"] == 1


def test_post_json_retries_timeout_then_gives_up(monkeypatch) -> None:
    """超时可重试：退避序列耗尽后抛 LLMError(timeout)。"""
    calls = {"count": 0}

    def fake_post(url, **_kwargs):
        calls["count"] += 1
        raise httpx.ConnectTimeout("timed out")

    monkeypatch.setattr("backend.app.core.llm_client.httpx.post", fake_post)

    with pytest.raises(LLMError) as exc_info:
        _post_json(retry_delays=(0.0, 0.0))

    assert exc_info.value.error_type == "timeout"
    assert calls["count"] == 3


def test_post_json_wraps_unexpected_exception_without_retry(monkeypatch) -> None:
    """非传输类异常（含测试桩）统一包装为 unexpected 且不重试。"""
    calls = {"count": 0}

    def fake_post(url, **_kwargs):
        calls["count"] += 1
        raise RuntimeError("stub failure")

    monkeypatch.setattr("backend.app.core.llm_client.httpx.post", fake_post)

    with pytest.raises(LLMError) as exc_info:
        _post_json()

    assert exc_info.value.error_type == "unexpected"
    assert calls["count"] == 1


def test_circuit_breaker_opens_and_fails_fast(monkeypatch) -> None:
    """连续失败达到阈值后熔断：后续请求不再发起真实网络调用。"""
    calls = {"count": 0}

    def fake_post(url, **_kwargs):
        calls["count"] += 1
        return _status_response(500)

    monkeypatch.setattr("backend.app.core.llm_client.httpx.post", fake_post)

    for _ in range(2):
        with pytest.raises(LLMError):
            _post_json(retry_delays=(), breaker_threshold=2, breaker_cooldown=60)
    assert calls["count"] == 2

    with pytest.raises(LLMError) as exc_info:
        _post_json(retry_delays=(), breaker_threshold=2, breaker_cooldown=60)

    assert exc_info.value.error_type == "circuit_open"
    assert calls["count"] == 2


def test_reset_circuit_breaker_allows_requests_again(monkeypatch) -> None:
    """复位熔断后请求恢复放行；探测成功即清零失败计数。"""
    calls = {"count": 0}

    def fake_post(url, **_kwargs):
        calls["count"] += 1
        if calls["count"] <= 2:
            return _status_response(500)
        return _ok_response({"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr("backend.app.core.llm_client.httpx.post", fake_post)

    for _ in range(2):
        with pytest.raises(LLMError):
            _post_json(retry_delays=(), breaker_threshold=2, breaker_cooldown=60)

    reset_circuit_breaker()
    response = _post_json(retry_delays=(), breaker_threshold=2, breaker_cooldown=60)

    assert response.status_code == 200


def test_post_json_rejects_disallowed_outbound_urls() -> None:
    """SSRF 基线：非法协议、云元数据地址、未放行的环回地址都在出站前被拒绝。"""
    with pytest.raises(ValueError):
        _post_json(url="ftp://localhost:11434/v1/chat/completions")
    with pytest.raises(ValueError):
        _post_json(url="http://169.254.169.254/latest/meta-data/")
    with pytest.raises(ValueError):
        _post_json(url="http://127.0.0.1:11434/v1/chat/completions", allow_private=False)


def test_parse_retry_delays() -> None:
    """退避配置解析：合法项保留、非法项忽略、空串表示不重试。"""
    assert parse_retry_delays("0.5,1.5") == (0.5, 1.5)
    assert parse_retry_delays("") == ()
    assert parse_retry_delays("abc,x") == ()
    assert parse_retry_delays("-1") == (0.0,)
