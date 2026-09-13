from __future__ import annotations

import hashlib
import html
import ipaddress
import re
import socket
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx


class VolcengineSearchError(RuntimeError):
    pass


class _TextParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_script = False
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() in {"script", "style", "noscript", "svg"}:
            self.in_script = True

    def handle_endtag(self, tag):
        if tag.lower() in {"script", "style", "noscript", "svg"}:
            self.in_script = False

    def handle_data(self, data):
        if not self.in_script:
            self.parts.append(data)


def _text_from_html(value: str) -> str:
    parser = _TextParser()
    parser.feed(value)
    return re.sub(r"\s+", " ", html.unescape(" ".join(parser.parts))).strip()


def _is_public_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return False
        host = parsed.hostname.lower().rstrip(".")
        if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
            return False
        try:
            addresses = [ipaddress.ip_address(host)]
        except ValueError:
            try:
                infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
            except socket.gaierror:
                return False
            addresses = []
            for info in infos:
                sockaddr = info[4]
                if sockaddr:
                    try:
                        addresses.append(ipaddress.ip_address(sockaddr[0]))
                    except ValueError:
                        return False
        return bool(addresses) and all(_is_public_address(address) for address in addresses)
    except (OSError, ValueError):
        return False


def _is_public_address(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return not (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_reserved
        or address.is_multicast
        or address.is_unspecified
    )


class VolcengineWebSearchProvider:
    def __init__(self, *, base_url: str, api_key: str, timeout_seconds: float = 30):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds

    async def search(self, query: str, *, count: int = 5) -> list[dict[str, Any]]:
        if not self.api_key:
            raise VolcengineSearchError("未配置豆包搜索 API Key")
        payload = {
            "Query": query,
            "SearchType": "web",
            "Count": count,
            "Filter": {"NeedContent": True, "NeedUrl": True},
            "NeedSummary": True,
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.post(self.base_url, headers=headers, json=payload)
                response.raise_for_status()
                body = response.json()
        except httpx.HTTPError as exc:
            raise VolcengineSearchError(f"豆包搜索请求失败: {exc}") from exc
        metadata = body.get("ResponseMetadata") if isinstance(body, dict) else None
        error = metadata.get("Error") if isinstance(metadata, dict) else None
        if error:
            raise VolcengineSearchError(f"豆包搜索业务错误 {error.get('Code', '')}: {error.get('Message', '未知错误')}")
        return self._normalize_hits(body)

    async def fetch_content(self, url: str) -> tuple[str, str]:
        if not _is_public_url(url):
            return "", "unavailable"
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds, follow_redirects=False, headers={"User-Agent": "evaluation-framework/0.1"}) as client:
                response = await client.get(url)
                if response.is_redirect:
                    location = response.headers.get("location")
                    redirect_url = urljoin(url, location) if location else ""
                    if not redirect_url or not _is_public_url(redirect_url):
                        return "", "unavailable"
                    response = await client.get(redirect_url)
                    if response.is_redirect:
                        return "", "unavailable"
                response.raise_for_status()
                content_type = response.headers.get("content-type", "")
                if "text/html" not in content_type and "text/plain" not in content_type:
                    return "", "unavailable"
                text = _text_from_html(response.text)
                return text[:16000], "success" if len(text) >= 120 else "unavailable"
        except httpx.HTTPError:
            return "", "failed"

    @staticmethod
    def _normalize_hits(body: Any) -> list[dict[str, Any]]:
        candidates: list[Any] = []
        if isinstance(body, list):
            candidates = body
        elif isinstance(body, dict):
            result = body.get("Result")
            if isinstance(result, dict) and isinstance(result.get("WebResults"), list):
                candidates = result["WebResults"]
            for key in ("results", "items", "data", "sources"):
                if candidates:
                    break
                value = body.get(key)
                if isinstance(value, list):
                    candidates = value
                    break
                if isinstance(value, dict):
                    for nested_key in ("results", "items", "sources"):
                        if isinstance(value.get(nested_key), list):
                            candidates = value[nested_key]
                            break
                    if candidates:
                        break
        hits = []
        for item in candidates:
            if not isinstance(item, dict):
                continue
            url = item.get("Url") or item.get("url") or item.get("link") or item.get("source_url")
            if not isinstance(url, str) or not url.startswith(("http://", "https://")):
                continue
            hits.append({
                "url": url,
                "title": str(item.get("Title") or item.get("title") or item.get("name") or ""),
                "snippet": str(item.get("Summary") or item.get("Snippet") or item.get("snippet") or item.get("summary") or item.get("content") or ""),
                "content": str(item.get("Content") or ""),
                "published_at": item.get("PublishTime") or item.get("published_at") or item.get("publish_time"),
                "raw": item,
            })
        return hits
