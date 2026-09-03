"""LLM 出站请求的统一传输层：SSRF 校验、按错误类别重试、熔断与结构化日志。

四条 LLM 链路（RAG 同步/流式回答、HyDE 改写、关系抽取）共用这里的传输原语，
让超时、限流、鉴权失败等故障拥有统一分类（LLMError.error_type）、统一的重试
退避策略和统一的观测日志；业务层只捕获 LLMError 决定降级方式，不再各自解析
httpx 异常。熔断按端点统计连续失败，超过阈值后快速失败一个冷却周期，避免
模型服务故障期间每个请求都等满超时。
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Sequence

import httpx

from backend.app.core.http_guard import validate_outbound_url

logger = logging.getLogger(__name__)

# 视为瞬时故障、值得重试的状态码：限流与网关类服务端错误。
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class LLMError(Exception):
    """LLM 调用最终失败。error_type 用于降级归因与监控分类。"""

    def __init__(self, error_type: str, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.error_type = error_type
        self.status_code = status_code


class _CircuitBreaker:
    """按端点统计连续失败；超过阈值后快速失败一个冷却周期。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._consecutive_failures: dict[str, int] = {}
        self._opened_until: dict[str, float] = {}

    def check(self, key: str, threshold: int, cooldown: float) -> None:
        """熔断打开期间直接抛 LLMError 快速失败；冷却结束则放行探测请求。"""
        with self._lock:
            until = self._opened_until.get(key)
            if until is None:
                return
            if until > time.monotonic():
                raise LLMError("circuit_open", f"模型端点熔断中，快速失败：{key}")
            self._consecutive_failures.pop(key, None)
            self._opened_until.pop(key, None)

    def record_failure(self, key: str, threshold: int, cooldown: float) -> None:
        with self._lock:
            failures = self._consecutive_failures.get(key, 0) + 1
            self._consecutive_failures[key] = failures
            if 0 < threshold <= failures:
                self._opened_until[key] = time.monotonic() + cooldown
                logger.error("模型端点连续失败 %d 次，熔断 %.0f 秒：%s", failures, cooldown, key)

    def record_success(self, key: str) -> None:
        with self._lock:
            self._consecutive_failures.pop(key, None)
            self._opened_until.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._consecutive_failures.clear()
            self._opened_until.clear()


_BREAKER = _CircuitBreaker()


def reset_circuit_breaker() -> None:
    """清空熔断状态；供测试与运维复位使用。"""
    _BREAKER.reset()


def breaker_check(key: str, threshold: int, cooldown: float) -> None:
    """供不经过 post_json 的调用方（如流式请求）在发起前检查熔断状态。"""
    _BREAKER.check(key, threshold, cooldown)


def breaker_record_success(key: str) -> None:
    _BREAKER.record_success(key)


def breaker_record_failure(key: str, threshold: int, cooldown: float) -> None:
    _BREAKER.record_failure(key, threshold, cooldown)


def parse_retry_delays(raw: str) -> tuple[float, ...]:
    """把逗号分隔的重试退避秒数配置解析为序列；非法项忽略，空串表示不重试。"""
    values: list[float] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            values.append(max(0.0, float(part)))
        except ValueError:
            continue
    return tuple(values)


def post_json(
    *,
    url: str,
    headers: dict[str, str],
    payload: dict,
    timeout: float,
    retry_delays: Sequence[float] = (),
    allow_private: bool = True,
    breaker_threshold: int = 0,
    breaker_cooldown: float = 0.0,
    label: str = "LLM 请求",
    model: str = "",
    prompt_version: str = "",
) -> httpx.Response:
    """SSRF 校验与熔断检查后发起 POST；瞬时错误按退避序列重试，最终失败抛 LLMError。

    重试只覆盖瞬时类别（限流/5xx/超时/连接失败）；4xx 与未分类异常直接失败，
    由调用方按 error_type 决定降级。每次失败尝试都计入熔断统计。
    """
    # 出站前强制校验：协议白名单、云元数据黑名单、解析后 IP 边界（含私网/环回策略）。
    validated_url = validate_outbound_url(url, allow_private=allow_private)
    _BREAKER.check(validated_url, breaker_threshold, breaker_cooldown)
    delays: list[float | None] = [*retry_delays, None]
    last_error: LLMError | None = None
    retryable = False
    for attempt, delay in enumerate(delays, start=1):
        started = time.perf_counter()
        try:
            # 仅请求已通过边界校验的 URL，且不跟随重定向，防止校验后被跳转绕过。
            response = httpx.post(
                validated_url,
                headers=headers,
                json=payload,
                timeout=timeout,
                follow_redirects=False,
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            error_type = "rate_limited" if status == 429 else ("http_5xx" if status >= 500 else "http_4xx")
            last_error = LLMError(error_type, f"HTTP {status}", status_code=status)
            retryable = status in _RETRYABLE_STATUS
        except httpx.TimeoutException:
            last_error = LLMError("timeout", f"请求超时（timeout={timeout}s）")
            retryable = True
        except httpx.HTTPError as exc:
            last_error = LLMError("connect", str(exc) or exc.__class__.__name__)
            retryable = True
        except Exception as exc:
            _BREAKER.record_failure(validated_url, breaker_threshold, breaker_cooldown)
            logger.error("%s 出现未分类异常（不重试）：%s", label, exc)
            raise LLMError("unexpected", str(exc) or exc.__class__.__name__) from exc
        else:
            _BREAKER.record_success(validated_url)
            usage: dict = {}
            try:
                usage = response.json().get("usage") or {}
            except ValueError:
                pass
            logger.info(
                "%s 成功 model=%s prompt_version=%s latency_ms=%d prompt_tokens=%s completion_tokens=%s",
                label,
                model,
                prompt_version,
                int((time.perf_counter() - started) * 1000),
                usage.get("prompt_tokens"),
                usage.get("completion_tokens"),
            )
            return response
        if delay is not None and retryable:
            _BREAKER.record_failure(validated_url, breaker_threshold, breaker_cooldown)
            logger.warning(
                "%s 瞬时失败 error_type=%s detail=%s，%.1fs 后进行第 %d/%d 次重试",
                label,
                last_error.error_type,
                last_error,
                delay,
                attempt,
                len(delays) - 1,
            )
            time.sleep(delay)
            continue
        _BREAKER.record_failure(validated_url, breaker_threshold, breaker_cooldown)
        logger.error("%s 最终失败 error_type=%s detail=%s", label, last_error.error_type, last_error)
        raise last_error
    raise last_error  # 循环每轮必然 return 或 raise，此行仅作类型兜底
