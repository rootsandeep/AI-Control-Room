"""Talks to the AI model over the widely used "chat completions" format.

Gemini, Groq and many others accept this format, so changing provider means
changing settings, not code.
"""

import logging
import time
from typing import Protocol

import httpx

log = logging.getLogger(__name__)


class ModelError(Exception):
    """The model could not answer. The message is safe to show to operators."""


class Model(Protocol):
    name: str

    def complete(self, messages: list[dict], tools: list[dict]) -> tuple[dict, dict]:
        """Return the assistant's message, exactly as received, and the token usage."""


class ChatModel:
    def __init__(self, url: str, key: str, name: str, transport: httpx.BaseTransport | None = None):
        self.name = name
        self._client = httpx.Client(
            base_url=url.rstrip("/") + "/",
            headers={"Authorization": f"Bearer {key}"},
            timeout=45,
            transport=transport,
        )

    def complete(self, messages: list[dict], tools: list[dict]) -> tuple[dict, dict]:
        body = {"model": self.name, "messages": messages, "max_tokens": 2000}
        if tools:
            body["tools"] = tools
        response = self._send(body)
        try:
            data = response.json()
            message = data["choices"][0]["message"]
            for call in message.get("tool_calls") or []:
                if not isinstance(call["id"] and call["function"]["name"], str):
                    raise TypeError("bad tool call")
            if message["role"] != "assistant":
                raise ValueError("unexpected role")
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
            raise ModelError("The model sent an answer we could not read") from error
        return message, data.get("usage") or {}

    def _send(self, body: dict) -> httpx.Response:
        for attempt in (1, 2):
            try:
                response = self._client.post("chat/completions", json=body)
            except httpx.TimeoutException as error:
                raise ModelError("The model took too long to answer") from error
            except httpx.HTTPError as error:
                raise ModelError("Could not reach the model") from error
            if response.status_code < 500 or attempt == 2:
                break
            time.sleep(1)  # a busy server often recovers in a moment
        if response.is_success:
            return response
        log.warning("Model returned %s: %s", response.status_code, response.text[:500])
        if response.status_code == 429:
            raise ModelError("The model's usage limit was reached. Try again later.")
        if response.status_code < 500:
            raise ModelError(f"The model refused the request (code {response.status_code}). Check the key and model name.")
        raise ModelError(f"The model is having problems (code {response.status_code})")
