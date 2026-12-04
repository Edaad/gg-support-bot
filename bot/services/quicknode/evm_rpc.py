"""Small EVM JSON-RPC client for the native-coin poller and find verifier.

Unlike ``sources._rpc`` it keeps the node's error code and message, and marks the
errors that will never succeed on retry (pruned state, method missing, archive
access refused) as permanent, so callers hold instead of retrying for hours.
"""

from __future__ import annotations

from typing import Any

import httpx

DEFAULT_TIMEOUT_SEC = 15.0
TRACE_TIMEOUT_SEC = 60.0

_PERMANENT_MARKERS = (
    "missing trie node",
    "pruned",
    "archive",
    "not available",
    "does not exist",
    "method not found",
    "not supported",
    "unsupported",
    "header not found",
)


class RpcError(Exception):
    def __init__(self, method: str, code: int | None, message: str, *, permanent: bool):
        super().__init__(f"{method}: {code} {message}")
        self.method = method
        self.code = code
        self.message = message
        self.permanent = permanent


def _is_permanent(code: int | None, message: str) -> bool:
    text = (message or "").lower()
    if code == -32601:  # method not found
        return True
    return any(marker in text for marker in _PERMANENT_MARKERS)


class EvmRpc:
    """One endpoint. Use as an async context manager; never logs the URL."""

    def __init__(self, url: str, *, timeout: float = DEFAULT_TIMEOUT_SEC):
        self._url = url
        self._client = httpx.AsyncClient(timeout=timeout)

    async def __aenter__(self) -> "EvmRpc":
        return self

    async def __aexit__(self, *exc) -> None:
        await self._client.aclose()

    async def call(
        self, method: str, params: list, *, timeout: float | None = None
    ) -> Any:
        try:
            resp = await self._client.post(
                self._url,
                json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                timeout=timeout or httpx.USE_CLIENT_DEFAULT,
            )
        except httpx.HTTPError as exc:
            raise RpcError(method, None, type(exc).__name__, permanent=False) from exc
        try:
            data = resp.json()
        except ValueError:
            data = None
        if isinstance(data, dict) and data.get("error"):
            err = data["error"] if isinstance(data["error"], dict) else {}
            code = err.get("code")
            message = str(err.get("message") or data["error"])[:300]
            raise RpcError(
                method, code, message, permanent=_is_permanent(code, message)
            )
        if resp.status_code >= 400:
            message = f"http {resp.status_code}"
            raise RpcError(
                method,
                resp.status_code,
                message,
                permanent=resp.status_code in (404, 405),
            )
        if not isinstance(data, dict):
            raise RpcError(method, None, "bad response", permanent=False)
        return data.get("result")

    # ------------------------------------------------------------ helpers

    async def block(self, tag: int | str, *, full: bool) -> dict:
        ref = hex(tag) if isinstance(tag, int) else tag
        result = await self.call("eth_getBlockByNumber", [ref, full])
        if not isinstance(result, dict) or not result.get("hash"):
            raise RpcError(
                "eth_getBlockByNumber", None, f"no block {ref}", permanent=False
            )
        return result

    async def balance(self, address: str, height: int) -> int:
        return int(await self.call("eth_getBalance", [address, hex(height)]), 16)

    async def nonce(self, address: str, height: int) -> int:
        return int(
            await self.call("eth_getTransactionCount", [address, hex(height)]), 16
        )

    async def code(self, address: str, height: int) -> str:
        return str(await self.call("eth_getCode", [address, hex(height)]) or "0x")

    async def trace_block_diff(self, height: int) -> list:
        result = await self.call(
            "debug_traceBlockByNumber",
            [
                hex(height),
                {
                    "tracer": "prestateTracer",
                    "tracerConfig": {"diffMode": True},
                    "timeout": "55s",
                },
            ],
            timeout=TRACE_TIMEOUT_SEC,
        )
        if not isinstance(result, list):
            raise RpcError(
                "debug_traceBlockByNumber", None, "not a list", permanent=False
            )
        return result


async def final_height(rpc: EvmRpc, chain: str, *, eth_confirmations: int) -> int:
    """Same finality rule as the hint verifier (``sources._fetch_evm``)."""
    from bot.services.quicknode import config as qc

    if chain == qc.ETHEREUM:
        latest = int(await rpc.call("eth_blockNumber", []), 16)
        return latest - (eth_confirmations - 1)
    tag = "finalized" if chain == qc.BSC else "safe"
    head = await rpc.block(tag, full=False)
    return int(head["number"], 16)
