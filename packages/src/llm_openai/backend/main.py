# Copyright 2026 AstercoreTeam
# Copyright 2026 qincnd <qincnd@qq.com>
# Copyright 2026 XueZicheng <xuezicheng842@outlook.com>
# SPDX-License-Identifier: AGPL-3.0-only

"""OpenAI- and Anthropic-compatible chat provider using global LLM settings."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from typing import Any
from urllib.parse import urlparse, urlsplit, urlunsplit

import httpx

from freeocs.sdk import ChatResult, PackageContext, ProviderError

ANTHROPIC_VERSION = "2023-06-01"
_DATA_URL_RE = re.compile(r"^data:([^;,]+);base64,(.+)$", re.IGNORECASE | re.DOTALL)


def _join_url_path(base_url: str, suffix: str) -> str:
    """Append ``suffix`` to ``base_url`` path while preserving any query string."""
    parts = urlsplit(base_url.strip())
    path = parts.path.rstrip("/")
    joined = f"{path}/{suffix.lstrip('/')}" if path else f"/{suffix.lstrip('/')}"
    return urlunsplit((parts.scheme, parts.netloc, joined, parts.query, parts.fragment))


def _strip_known_endpoint(base_url: str) -> str:
    """Strip trailing ``/chat/completions`` or ``/messages`` while preserving query."""
    parts = urlsplit(base_url.strip())
    path = parts.path.rstrip("/")
    for suffix in ("/chat/completions", "/messages"):
        if path.lower().endswith(suffix):
            path = path[: -len(suffix)].rstrip("/")
            break
    return urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))


def _content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        chunks: list[str] = []
        for part in content:
            if isinstance(part, str):
                chunks.append(part)
            elif isinstance(part, dict) and part.get("type") == "text":
                chunks.append(str(part.get("text") or ""))
        return "\n".join(chunk for chunk in chunks if chunk)
    return str(content or "")


def _to_anthropic_blocks(content: Any) -> list[dict[str, Any]]:
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    if not isinstance(content, list):
        text = str(content or "")
        return [{"type": "text", "text": text}] if text else []
    blocks: list[dict[str, Any]] = []
    for part in content:
        if isinstance(part, str):
            if part:
                blocks.append({"type": "text", "text": part})
            continue
        if not isinstance(part, dict):
            continue
        kind = str(part.get("type") or "")
        if kind == "text":
            text = str(part.get("text") or "")
            if text:
                blocks.append({"type": "text", "text": text})
        elif kind == "image_url":
            image_url = part.get("image_url")
            url = image_url.get("url") if isinstance(image_url, dict) else str(image_url or "")
            match = _DATA_URL_RE.match(str(url or "").strip())
            if match:
                blocks.append(
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": match.group(1).strip(),
                            "data": match.group(2).strip(),
                        },
                    }
                )
            elif url:
                blocks.append({"type": "image", "source": {"type": "url", "url": str(url)}})
        elif kind in {"image", "tool_use", "tool_result", "thinking"}:
            blocks.append(dict(part))
    return blocks


def _convert_messages_to_anthropic(
    messages: Sequence[dict[str, Any]],
) -> tuple[str, list[dict[str, Any]]]:
    system_parts: list[str] = []
    converted: list[dict[str, Any]] = []
    for raw in messages:
        if not isinstance(raw, dict):
            continue
        role = str(raw.get("role") or "user").strip().lower()
        content = raw.get("content")
        if role == "system":
            text = _content_to_text(content).strip()
            if text:
                system_parts.append(text)
            continue
        if role == "tool":
            tool_call_id = str(raw.get("tool_call_id") or "").strip()
            text = _content_to_text(content)
            blocks: list[dict[str, Any]] = (
                [{"type": "tool_result", "tool_use_id": tool_call_id, "content": text}]
                if tool_call_id
                else ([{"type": "text", "text": text}] if text else [])
            )
            mapped_role = "user"
        elif role == "assistant":
            blocks = _to_anthropic_blocks(content)
            for call in raw.get("tool_calls") or []:
                if not isinstance(call, dict):
                    continue
                fn = call.get("function") or {}
                raw_args = fn.get("arguments", "{}")
                if isinstance(raw_args, str):
                    try:
                        parsed_args = json.loads(raw_args)
                    except json.JSONDecodeError:
                        parsed_args = {"raw": raw_args}
                elif isinstance(raw_args, dict):
                    parsed_args = raw_args
                else:
                    parsed_args = {}
                blocks.append(
                    {
                        "type": "tool_use",
                        "id": str(call.get("id") or ""),
                        "name": str(fn.get("name") or ""),
                        "input": parsed_args,
                    }
                )
            mapped_role = "assistant"
        else:
            blocks = _to_anthropic_blocks(content)
            mapped_role = "user"

        if not blocks:
            continue
        if converted and converted[-1]["role"] == mapped_role:
            converted[-1]["content"].extend(blocks)
        else:
            converted.append({"role": mapped_role, "content": blocks})

    if not converted:
        converted.append({"role": "user", "content": [{"type": "text", "text": "Hello"}]})
    elif converted[0]["role"] != "user":
        converted.insert(0, {"role": "user", "content": [{"type": "text", "text": "请继续。"}]})

    # Simplify single text block messages to plain strings for maximum proxy compatibility.
    simplified: list[dict[str, Any]] = []
    for item in converted:
        blocks = item["content"]
        if len(blocks) == 1 and blocks[0].get("type") == "text":
            simplified.append({"role": item["role"], "content": blocks[0]["text"]})
        else:
            simplified.append(item)
    return "\n\n".join(system_parts), simplified


def _convert_tools_to_anthropic(tools: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    converted: list[dict[str, Any]] = []
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        if tool.get("type") == "function" and isinstance(tool.get("function"), dict):
            fn = tool["function"]
            converted.append(
                {
                    "name": str(fn.get("name") or ""),
                    "description": str(fn.get("description") or ""),
                    "input_schema": fn.get("parameters") or {"type": "object", "properties": {}},
                }
            )
        elif tool.get("name"):
            converted.append(dict(tool))
    return converted


def _convert_tool_choice_to_anthropic(tool_choice: str | dict[str, Any] | None) -> dict[str, Any] | None:
    if tool_choice is None or tool_choice == "auto":
        return {"type": "auto"}
    if tool_choice == "required":
        return {"type": "any"}
    if tool_choice == "none":
        return None
    if isinstance(tool_choice, dict):
        if tool_choice.get("type") == "function" and isinstance(tool_choice.get("function"), dict):
            name = str(tool_choice["function"].get("name") or "").strip()
            if name:
                return {"type": "tool", "name": name}
        if tool_choice.get("type") in {"auto", "any", "tool"}:
            return dict(tool_choice)
    return {"type": "auto"}


class OpenAICompatibleLLM:
    def __init__(self, api: PackageContext) -> None:
        self.api = api
        self._client: httpx.Client | None = None

    def _settings(self) -> dict[str, Any]:
        get = self.api.core_settings.get
        return {
            "api_protocol": str(get("llm", "api_protocol", "auto") or "auto").strip().lower(),
            "base_url": str(get("llm", "base_url", "") or "").strip(),
            "api_key": str(get("llm", "api_key", "") or "").strip(),
            "model": str(get("llm", "model", "") or "").strip(),
            "deep_thinking": bool(get("llm", "deep_thinking", False)),
            "temperature": float(get("llm", "temperature", 0.2) or 0.2),
            "max_tokens": int(get("llm", "max_tokens", 2048) or 2048),
            "timeout": float(get("llm", "timeout", 300) or 300),
            "extra_headers": get("llm", "extra_headers", "") or "",
        }

    def _resolve_protocol(self, settings: dict[str, Any]) -> str:
        configured = str(settings.get("api_protocol") or "auto").strip().lower()
        if configured in {"openai", "anthropic"}:
            return configured
        base_url = str(settings.get("base_url") or "").strip()
        parts = urlsplit(base_url)
        path = parts.path.rstrip("/").lower()
        host = (parts.hostname or "").lower()
        if path.endswith("/chat/completions"):
            return "openai"
        if path.endswith("/messages") or "anthropic.com" in host or "/anthropic" in path:
            return "anthropic"
        if str(settings.get("api_key") or "").startswith("sk-ant-"):
            return "anthropic"
        return "openai"

    def _endpoint(self, base_url: str, *, protocol: str = "openai") -> str:
        parts = urlsplit(base_url.strip())
        path = parts.path.rstrip("/")
        lower_path = path.lower()
        if protocol == "anthropic":
            if lower_path.endswith("/messages"):
                return urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))
            if lower_path.endswith("/v1"):
                return _join_url_path(base_url, "messages")
            return _join_url_path(base_url, "v1/messages")
        if lower_path.endswith("/chat/completions"):
            return urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))
        return _join_url_path(base_url, "chat/completions")

    def _models_endpoints(self, base_url: str) -> list[str]:
        base = _strip_known_endpoint(base_url)
        parts = urlsplit(base)
        path = parts.path.rstrip("/")
        endpoints = [_join_url_path(base, "models")]
        if not path.lower().endswith("/v1"):
            endpoints.append(_join_url_path(base, "v1/models"))
        return endpoints

    def _headers(self, settings: dict[str, Any], *, protocol: str = "openai") -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        api_key = str(settings.get("api_key") or "").strip()
        if protocol == "anthropic":
            headers["anthropic-version"] = ANTHROPIC_VERSION
            if api_key:
                headers["x-api-key"] = api_key
        elif api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        extra = settings.get("extra_headers")
        if isinstance(extra, str) and extra.strip():
            try:
                parsed = json.loads(extra)
            except json.JSONDecodeError as exc:
                raise ProviderError(f"额外请求头不是合法 JSON：{exc}") from exc
            if isinstance(parsed, dict):
                headers.update({str(k): str(v) for k, v in parsed.items()})
        return headers

    def _check_api_key_on_404(
        self,
        client: httpx.Client,
        settings: dict[str, Any],
        *,
        protocol: str = "openai",
    ) -> str:
        """Probe ``/models`` after a 404 to report whether the API key is usable."""
        api_key = str(settings.get("api_key") or "").strip()
        base_url = str(settings.get("base_url") or "").strip()
        model = str(settings.get("model") or "").strip()
        host = (urlparse(base_url).hostname or "").lower()
        is_local = host in {"127.0.0.1", "localhost", "::1"}
        if not api_key and not is_local:
            return "API Key 未填写，请到设置 → 大模型填写有效的 API Key"

        headers = self._headers(settings, protocol=protocol)
        probe_timeout = min(10.0, float(settings.get("timeout") or 10.0))
        last_status: int | None = None
        last_error = ""
        for url in self._models_endpoints(base_url):
            try:
                resp = client.get(url, headers=headers, timeout=probe_timeout)
            except httpx.RequestError as exc:
                last_error = str(exc)
                continue
            last_status = resp.status_code
            if resp.status_code in {401, 403}:
                return (
                    f"API Key 不可用（鉴权返回 HTTP {resp.status_code}），"
                    "请到设置 → 大模型检查或更换 API Key"
                )
            if 200 <= resp.status_code < 300:
                available_models: list[str] = []
                try:
                    body = resp.json()
                    items = body.get("data") if isinstance(body, dict) else body
                    if isinstance(items, list):
                        for item in items:
                            if isinstance(item, dict) and item.get("id"):
                                available_models.append(str(item["id"]))
                except ValueError:
                    pass
                if available_models and model and model not in available_models:
                    sample = "、".join(available_models[:5])
                    return (
                        f"API Key 可用，但模型「{model}」不存在或无权限"
                        f"（可用示例：{sample}），请到设置 → 大模型检查模型名"
                    )
                return (
                    f"API Key 可用，但请求地址或模型「{model}」返回 404，"
                    "请到设置 → 大模型检查 API 地址、协议和模型名"
                )
            if resp.status_code != 404:
                break
        if last_status == 404:
            return (
                "无法验证 API Key（/models 同样返回 HTTP 404），"
                "请到设置 → 大模型检查 API 地址（如是否缺少 /v1）、协议及 API Key"
            )
        if last_status is not None:
            return (
                f"无法验证 API Key（检查接口返回 HTTP {last_status}），"
                "请到设置 → 大模型检查 API Key、模型名和 API 地址"
            )
        return (
            f"无法验证 API Key（{last_error or '网络异常'}），"
            "请到设置 → 大模型检查 API Key、模型名和 API 地址"
        )

    def _build_openai_payload(
        self,
        settings: dict[str, Any],
        messages: Sequence[dict[str, Any]],
        *,
        tools: Sequence[dict[str, Any]] | None,
        tool_choice: str | dict[str, Any] | None,
        temperature: float | None,
        max_tokens: int | None,
        response_format: dict[str, Any] | None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": settings["model"],
            "messages": list(messages),
            "temperature": settings["temperature"] if temperature is None else float(temperature),
            "max_tokens": settings["max_tokens"] if max_tokens is None else int(max_tokens),
            "stream": False,
        }
        # DeepSeek defaults to thinking mode. Only send this for DeepSeek
        # endpoints; generic OpenAI-compatible servers may reject the field.
        if "deepseek" in settings["base_url"].lower() or settings["model"].lower().startswith("deepseek"):
            payload["thinking"] = {
                "type": "enabled" if settings.get("deep_thinking") else "disabled"
            }
        if tools:
            payload["tools"] = list(tools)
            payload["tool_choice"] = tool_choice or "auto"
        if response_format is not None:
            payload["response_format"] = response_format
        return payload

    def _build_anthropic_payload(
        self,
        settings: dict[str, Any],
        messages: Sequence[dict[str, Any]],
        *,
        tools: Sequence[dict[str, Any]] | None,
        tool_choice: str | dict[str, Any] | None,
        temperature: float | None,
        max_tokens: int | None,
    ) -> dict[str, Any]:
        system_text, anthropic_messages = _convert_messages_to_anthropic(messages)
        resolved_max_tokens = max(1, settings["max_tokens"] if max_tokens is None else int(max_tokens))
        resolved_temp = settings["temperature"] if temperature is None else float(temperature)
        payload: dict[str, Any] = {
            "model": settings["model"],
            "max_tokens": resolved_max_tokens,
            "messages": anthropic_messages,
        }
        if system_text:
            payload["system"] = system_text
        if settings.get("deep_thinking") and resolved_max_tokens > 1024:
            payload["thinking"] = {
                "type": "enabled",
                "budget_tokens": min(max(1024, resolved_max_tokens // 2), resolved_max_tokens - 1),
            }
        else:
            payload["temperature"] = min(1.0, max(0.0, resolved_temp))
        if tools:
            converted_tools = _convert_tools_to_anthropic(tools)
            if converted_tools:
                payload["tools"] = converted_tools
                converted_choice = _convert_tool_choice_to_anthropic(tool_choice)
                if converted_choice is not None:
                    payload["tool_choice"] = converted_choice
        return payload

    def _parse_openai_response(self, data: Any) -> ChatResult:
        try:
            choice = data["choices"][0]
            message = choice.get("message") or {}
            if not isinstance(message, dict):
                raise ValueError("message 不是对象")
            return ChatResult(
                message=message,
                finish_reason=str(choice.get("finish_reason", "") or ""),
                usage=data.get("usage") or {},
                raw=data if isinstance(data, dict) else {},
            )
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ProviderError(f"模型响应缺少 choices/message：{exc}", provider="llm_openai") from exc

    def _parse_anthropic_response(self, data: Any) -> ChatResult:
        if not isinstance(data, dict):
            raise ProviderError("Anthropic 模型响应不是 JSON 对象", provider="llm_openai")
        blocks = data.get("content")
        if not isinstance(blocks, list):
            raise ProviderError("Anthropic 模型响应缺少 content 数组", provider="llm_openai")
        text_parts: list[str] = []
        reasoning_parts: list[str] = []
        tool_calls: list[dict[str, Any]] = []
        for block in blocks:
            if not isinstance(block, dict):
                continue
            kind = str(block.get("type") or "")
            if kind == "text":
                text_parts.append(str(block.get("text") or ""))
            elif kind == "thinking":
                reasoning_parts.append(str(block.get("thinking") or ""))
            elif kind == "tool_use":
                tool_calls.append(
                    {
                        "id": str(block.get("id") or ""),
                        "type": "function",
                        "function": {
                            "name": str(block.get("name") or ""),
                            "arguments": json.dumps(block.get("input") or {}, ensure_ascii=False),
                        },
                    }
                )
        message: dict[str, Any] = {
            "role": str(data.get("role") or "assistant"),
            "content": "\n".join(part for part in text_parts if part),
        }
        if reasoning_parts:
            message["reasoning_content"] = "\n".join(part for part in reasoning_parts if part)
        if tool_calls:
            message["tool_calls"] = tool_calls

        raw_usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        input_tokens = int(raw_usage.get("input_tokens") or 0)
        output_tokens = int(raw_usage.get("output_tokens") or 0)
        cache_read = int(raw_usage.get("cache_read_input_tokens") or 0)
        cache_create = int(raw_usage.get("cache_creation_input_tokens") or 0)
        total_input = input_tokens + cache_read + cache_create
        usage = {
            "prompt_tokens": total_input,
            "completion_tokens": output_tokens,
            "total_tokens": total_input + output_tokens,
            "prompt_cache_hit_tokens": cache_read,
            "prompt_cache_miss_tokens": max(0, total_input - cache_read),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
        }
        return ChatResult(
            message=message,
            finish_reason=str(data.get("stop_reason") or ""),
            usage=usage,
            raw=data,
        )

    def chat(
        self,
        messages: Sequence[dict[str, Any]],
        *,
        tools: Sequence[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        response_format: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> ChatResult:
        settings = self._settings()
        if not settings["base_url"]:
            raise ProviderError("未配置大模型 API 地址，请到设置 → 大模型填写")
        if not settings["model"]:
            raise ProviderError("未配置模型名，请到设置 → 大模型填写")
        protocol = self._resolve_protocol(settings)
        if protocol == "anthropic":
            payload = self._build_anthropic_payload(
                settings,
                messages,
                tools=tools,
                tool_choice=tool_choice,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        else:
            payload = self._build_openai_payload(
                settings,
                messages,
                tools=tools,
                tool_choice=tool_choice,
                temperature=temperature,
                max_tokens=max_tokens,
                response_format=response_format,
            )
        try:
            with httpx.Client(timeout=float(timeout or settings["timeout"])) as client:
                response = client.post(
                    self._endpoint(settings["base_url"], protocol=protocol),
                    headers=self._headers(settings, protocol=protocol),
                    json=payload,
                )
                if response.status_code == 404:
                    detail = (response.text or "")[:1000]
                    diagnosis = self._check_api_key_on_404(client, settings, protocol=protocol)
                    message = f"模型调用返回 HTTP 404：{diagnosis}；已暂停答题"
                    if detail:
                        message = f"{message}（服务返回：{detail[:200]}）"
                    raise ProviderError(
                        message,
                        provider="llm_openai",
                        status=404,
                        retryable=False,
                        detail=detail,
                    )
                response.raise_for_status()
                data = response.json()
        except ProviderError:
            raise
        except httpx.HTTPStatusError as exc:
            detail = (exc.response.text or "")[:1000]
            raise ProviderError(
                f"模型服务返回 HTTP {exc.response.status_code}：{detail}",
                provider="llm_openai",
                status=exc.response.status_code,
                retryable=exc.response.status_code >= 500 or exc.response.status_code == 429,
                detail=detail,
            ) from exc
        except httpx.RequestError as exc:
            raise ProviderError(
                f"无法连接模型服务：{exc}",
                provider="llm_openai",
                retryable=True,
            ) from exc
        except (ValueError, KeyError, IndexError) as exc:
            raise ProviderError(f"模型响应格式异常：{exc}", provider="llm_openai") from exc

        if protocol == "anthropic":
            return self._parse_anthropic_response(data)
        return self._parse_openai_response(data)

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None


def setup(api: PackageContext) -> None:
    api.provide("llm.chat", OpenAICompatibleLLM(api))
