"""出站 LLM 请求的 SSRF 基线防护：协议白名单 + 解析后 IP 边界校验。

本项目默认通过 localhost 上的 Ollama 提供模型服务，因此私网/环回地址通过
Settings.llm_allow_private_endpoints 显式放行（默认开启）；云元数据端点与
链路本地/组播/保留地址段一律阻断。域名在请求前解析并逐一校验所有地址，
缓解 DNS rebinding 与纯域名绕过。httpx 默认不跟随重定向，无需额外关闭。
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

_METADATA_HOSTS = {"metadata.google.internal", "metadata.goog"}
_ALLOWED_SCHEMES = ("http", "https")
_CHAT_COMPLETIONS_PATH = "/chat/completions"


def llm_chat_endpoint(api_base: str, allow_private: bool = True) -> str:
    """从 API base 拼接 chat/completions 端点并完成出站校验，非法配置抛 ValueError。"""
    return validate_outbound_url(api_base.rstrip("/") + _CHAT_COMPLETIONS_PATH, allow_private=allow_private)


def validate_outbound_url(url: str, allow_private: bool = True) -> str:
    """校验服务端将要请求的 URL，非法时抛出 ValueError，合法时原样返回。"""
    parsed = urlparse(url)
    if parsed.scheme not in _ALLOWED_SCHEMES:
        raise ValueError(f"不允许的出站协议: {parsed.scheme or '(空)'}")
    host = parsed.hostname or ""
    if not host:
        raise ValueError("出站 URL 缺少主机名")
    if host.lower() in _METADATA_HOSTS:
        raise ValueError(f"出站目标命中云元数据黑名单: {host}")
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise ValueError(f"出站主机解析失败: {host}") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not allow_private and (ip.is_private or ip.is_loopback):
            raise ValueError(f"出站目标为私网/环回地址且未放行: {host} -> {ip}")
        # 链路本地段（含云元数据 169.254.169.254）、组播与未指定地址一律阻断；
        # 环回地址在部分平台解析为 ::1，其 is_reserved 恒为真，需显式豁免。
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified or (ip.is_reserved and not ip.is_loopback):
            raise ValueError(f"出站目标命中受限地址段: {host} -> {ip}")
    return url
