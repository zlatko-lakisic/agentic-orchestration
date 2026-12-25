"""
WebSocket protocol for the engine daemon.

The message shapes are a port of ``agentic-orchestration-web/server.mjs`` so existing
frontends can migrate at no cost:

===============  ===========================================================
Client → server  ``ping``, ``client_hello``, ``host_metrics_subscribe``,
                 ``host_metrics_unsubscribe``, ``chat``, ``direct_agent``, ``cancel``, ``rate``,
                 ``session_overlay_register``, ``session_overlay_clear``,
                 ``mcp_tunnel_response``, ``background_activity_cancel``
Server → client  ``hello``, ``pong``, ``host_metrics``, ``preflight``,
                 ``run_start``, ``status``, ``chunk``, ``run_end``, ``error``, ``rated``,
                 ``session_overlay_ack``, ``session_overlay_cleared``,
                 ``mcp_tunnel_request``
===============  ===========================================================

``status`` frames carry ``processing``, ``phase``, and a user-friendly ``message``
for Reach UIs (plus optional ``agentProviderId`` / ``step`` / ``code``). Legacy
stderr ``chunk`` lines still stream for older clients. When
``AGENTIC_SERVE_STREAM_THOUGHTS=1``, intermediate planner/agent text is also
emitted as ``chunk`` with ``stream: "thought"`` (ignored by stdout concatenators).
When ``AGENTIC_SERVE_STREAM_STDOUT=1``, the final answer may arrive as multiple
``stream: "stdout"`` chunks. Clients may send ``cancel`` with ``questionId`` to
stop one in-flight run without closing the socket. ``cancel`` with
``target: "overlay"`` / ``"background"`` (or no matching run while overlay
prepare is in progress) aborts the in-flight Ollama pull. ``background_activity_cancel``
does the same for dashboard / admin clients.

While a run executes, ``status`` keepalives repeat the current phase with the
elapsed time every ``AGENTIC_SERVE_HEARTBEAT_SECONDS`` seconds (default 10, ``0``
disables) and carry ``heartbeat: true`` plus ``elapsedMs``. Silent stretches — a
slow planner or model call emits no progress lines — would otherwise look like a
dead connection and trip client-side idle timeouts.

One deliberate extension: a ``question_id`` on ``chat`` / ``direct_agent`` opts into
**concurrent** runs, and every ``chunk`` / ``status`` / ``run_end`` carries it back so a client can
demux interleaved answers. Untagged messages keep the Node behavior — one run per
connection, guarded by a busy lock.

``chat`` / ``direct_agent`` also accept optional ordered
``images: [{mimeType, dataBase64, name?}]``. Omitted or empty keeps the text-only
behavior; non-empty runs a single vision completion instead of the planner / crew
(see ``orchestration.reach_multimodal``) and fails with ``vision_unavailable`` rather
than answering a camera prompt from a text-only model.

``direct_agent`` also accepts optional ``replyLocale`` / ``targetLanguage`` (BCP-47,
e.g. ``ko``, ``zh-Hans``). When set, unexpected-CJK stripping uses that target;
translator-style prompts still infer ``ko`` / ``zh-Hans`` / ``zh-Hant`` / ``ja``
when the field is omitted.

Optional session overlays (``AGENTIC_SERVE_SESSION_OVERLAY=1``) and MCP tunnels
(``AGENTIC_SERVE_MCP_TUNNEL=1``) are advertised on ``hello`` when enabled.
Optional speech sidecars (``AGENTIC_SPEECH_ENABLED=1``) add a ``speech`` object
with OpenAI-compatible STT/TTS base URLs for Reach clients.
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import os
import threading
import time
import uuid
import weakref
from pathlib import Path
from typing import Any, Callable

from starlette.websockets import WebSocket, WebSocketDisconnect

from orchestration.serve import engine_version
from orchestration.serve.access import client_ip as resolve_client_ip
from orchestration.serve.access import is_loopback_address
from orchestration.serve.mtls_tls import peercert_from_scope
from orchestration.user_context import (
    Identity,
    IdentityRequiredError,
    normalize_requested_session_id,
    resolve_identity,
    resolve_request_session_id,
)

#: Close code for a policy violation (missing identity under AGENTIC_REQUIRE_IDENTITY).
WS_CLOSE_POLICY_VIOLATION = 1008

MAX_CONCURRENT_RUNS_DEFAULT = 8

#: Seconds between keepalive ``status`` frames while a run is executing.
HEARTBEAT_SECONDS_DEFAULT = 10.0


#: Messages that must wait for an in-flight overlay registration: they depend on the
#: overlay it is building (or replace it), so they keep their arrival order behind it.
_DEFER_DURING_OVERLAY = frozenset(
    {"chat", "direct_agent", "session_overlay_register", "session_overlay_clear"}
)
MAX_DEFERRED_MESSAGES = 32

#: Open connections, so a certificate revocation can drop sockets that are already up.
_LIVE_CONNECTIONS: "weakref.WeakSet[WsConnection]" = weakref.WeakSet()

# Per-request identity mirrored into ``os.environ`` for code that still reads it there.
# ContextVars (``bind_usage_context``) are authoritative; the env copy is only kept
# while exactly one run is active, because a process-global cannot describe two runs.
_RUN_ENV_IDENTITY_KEYS = (
    "AGENTIC_RUN_ID",
    "AGENTIC_APP_ID",
    "AGENTIC_CLIENT_IP",
    "AGENTIC_USER_ID",
    "AGENTIC_USER_NAME",
    "AGENTIC_API_TOKEN_ID",
)
_RUN_ENV_KEYS = (*_RUN_ENV_IDENTITY_KEYS, "AGENTIC_TOOL_ROOT")
_run_env_lock = threading.Lock()
_run_env_active = 0
_run_env_baseline: dict[str, str | None] = {}


def _restore_env(keys: tuple[str, ...]) -> None:
    for key in keys:
        old = _run_env_baseline.get(key)
        if old is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = old


def _enter_run_env(values: dict[str, str]) -> None:
    """Mirror one run's identity into the process env — only if it is the sole run."""
    global _run_env_active
    with _run_env_lock:
        _run_env_active += 1
        if _run_env_active == 1:
            _run_env_baseline.clear()
            _run_env_baseline.update({k: os.environ.get(k) for k in _RUN_ENV_KEYS})
            for key in _RUN_ENV_KEYS:
                value = values.get(key)
                if value:
                    os.environ[key] = value
        else:
            # A second run started: the env identity would now be wrong for one of
            # them, so drop it and let readers fall back to their ContextVars.
            _restore_env(_RUN_ENV_IDENTITY_KEYS)


def _exit_run_env() -> None:
    global _run_env_active
    with _run_env_lock:
        _run_env_active = max(0, _run_env_active - 1)
        if _run_env_active == 0:
            _restore_env(_RUN_ENV_KEYS)
            _run_env_baseline.clear()


def _is_run_cancelled(exc: BaseException) -> bool:
    """True for ``orchestration.dynamic_run.RunCancelled`` (cooperative cancellation)."""
    try:
        from orchestration import dynamic_run

        cancelled_type = getattr(dynamic_run, "RunCancelled", None)
    except Exception:  # noqa: BLE001
        cancelled_type = None
    if isinstance(cancelled_type, type) and isinstance(exc, cancelled_type):
        return True
    return exc.__class__.__name__ == "RunCancelled"


def _accepts_kwarg(fn: Callable[..., Any], name: str) -> bool:
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return name in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())


async def close_revoked_connections(tool_root: Path) -> int:
    """Close every open socket whose client certificate is now on the deny-list."""
    from orchestration.serve.mtls_ca import is_peercert_revoked

    closed = 0
    for conn in list(_LIVE_CONNECTIONS):
        cert = conn.peercert
        if not cert or not is_peercert_revoked(tool_root, cert):
            continue
        for event in list(conn._run_cancel_events.values()):  # noqa: SLF001
            event.set()
        with contextlib.suppress(Exception):
            await conn.send_error("client certificate revoked")
        with contextlib.suppress(Exception):
            await conn.ws.close(code=WS_CLOSE_POLICY_VIOLATION)
        closed += 1
    return closed


def client_ip_from_websocket(websocket: WebSocket) -> str:
    """Peer IP for Reach Topology / audit trails.

    ``X-Forwarded-For`` and friends are honoured only from a trusted proxy peer
    (loopback or ``AGENTIC_SERVE_TRUSTED_PROXIES``); any other peer's headers are
    self-asserted and would make the audit trail spoofable.
    """
    client = websocket.client
    peer = ""
    if client and getattr(client, "host", None):
        peer = str(client.host).strip()
    elif isinstance(client, (tuple, list)) and client:
        peer = str(client[0]).strip()
    return resolve_client_ip(websocket.headers, peer)


def max_concurrent_runs() -> int:
    import os

    raw = os.getenv("AGENTIC_SERVE_MAX_CONCURRENT_RUNS", "").strip()
    try:
        value = int(raw) if raw else MAX_CONCURRENT_RUNS_DEFAULT
    except ValueError:
        value = MAX_CONCURRENT_RUNS_DEFAULT
    return max(1, min(64, value))


def _question_id(message: dict[str, Any]) -> str | None:
    raw = message.get("question_id") or message.get("questionId")
    text = str(raw or "").strip()
    return text[:128] or None


def _truthy_env(name: str) -> bool:
    return str(os.environ.get(name) or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _stream_stdout_enabled() -> bool:
    return _truthy_env("AGENTIC_SERVE_STREAM_STDOUT")


def _stream_thoughts_enabled() -> bool:
    return _truthy_env("AGENTIC_SERVE_STREAM_THOUGHTS")


def heartbeat_seconds() -> float:
    """Interval for keepalive ``status`` frames while a run executes (0 disables).

    Long steps (planning, a slow model call) produce no progress lines, so
    clients would see silence and trip their own idle timeouts.
    """
    raw = str(os.environ.get("AGENTIC_SERVE_HEARTBEAT_SECONDS") or "").strip()
    try:
        value = float(raw) if raw else HEARTBEAT_SECONDS_DEFAULT
    except ValueError:
        value = HEARTBEAT_SECONDS_DEFAULT
    if value <= 0:
        return 0.0
    return max(1.0, min(300.0, value))


def _humanize_elapsed(seconds: float) -> str:
    total = max(0, int(seconds))
    if total < 60:
        return f"{total}s"
    minutes, secs = divmod(total, 60)
    if minutes < 60:
        return f"{minutes}m {secs:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m"


def _reach_images(message: dict[str, Any]) -> list[Any]:
    """Decode optional ``images`` on ``chat`` / ``direct_agent`` (empty = text-only)."""
    from orchestration.reach_multimodal import parse_reach_images

    return parse_reach_images(message.get("images"))


def _mcp_provider_ids(message: dict[str, Any]) -> list[str] | None:
    raw = message.get("mcp_provider_ids")
    if raw is None:
        raw = message.get("mcpProviderIds")
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise ValueError("mcpProviderIds must be a list of strings")
    return [str(x).strip() for x in raw if str(x).strip()]


def _reply_locale(message: dict[str, Any]) -> str | None:
    """Optional per-call target for unexpected-CJK stripping."""
    for key in (
        "reply_locale",
        "replyLocale",
        "target_language",
        "targetLanguage",
    ):
        raw = message.get(key)
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return None


class WsConnection:
    """One client connection: identity, host-metrics push, and run dispatch."""

    def __init__(self, websocket: WebSocket, *, tool_root: Path) -> None:
        self.ws = websocket
        self.tool_root = tool_root
        self.identity: Identity | None = None
        self.connection_id = str(uuid.uuid4())
        self.client_ip = client_ip_from_websocket(websocket)
        self._send_lock = asyncio.Lock()
        self._busy = False
        self._runs: set[asyncio.Task[None]] = set()
        self._runs_by_question: dict[str, asyncio.Task[None]] = {}
        self._run_cancel_events: dict[str, threading.Event] = {}
        self._metrics_task: asyncio.Task[None] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        # Latest phase/message so heartbeats repeat what the run is actually doing.
        self._last_phase: str | None = None
        self._last_message: str | None = None
        self._last_queue_extra: dict[str, Any] = {}
        self._overlay_preparing = False
        self._overlay_cancel = threading.Event()
        self._agent_states: dict[str, str] = {}
        self._overlay_agents: list[dict[str, Any]] = []
        #: In-flight ``session_overlay_register`` (runs off the receive loop).
        self._overlay_task: asyncio.Task[None] | None = None
        self._deferred: list[dict[str, Any]] = []
        #: Verified client certificate, kept so a later revocation can close this socket.
        self.peercert: dict[str, Any] | None = None
        # Worker threads outlive a cancelled asyncio task; count them so the busy
        # flag and the concurrency cap stay held until the thread really returns.
        self._worker_lock = threading.Lock()
        self._live_workers = 0
        self._untagged_workers = 0

    # ---- transport -------------------------------------------------------

    async def send(self, payload: dict[str, Any]) -> None:
        async with self._send_lock:
            with contextlib.suppress(RuntimeError, WebSocketDisconnect):
                await self.ws.send_json(payload)

    def send_threadsafe(self, payload: dict[str, Any]) -> None:
        """Send from a worker thread (progress callbacks run off the event loop)."""
        if self._loop is None:
            return
        with contextlib.suppress(RuntimeError):
            asyncio.run_coroutine_threadsafe(self.send(payload), self._loop)

    def emit_agent_state(
        self,
        agent_provider_id: str,
        state: str,
        *,
        reason: str | None = None,
        detail: str | None = None,
        model: str | None = None,
        progress: float | None = None,
        question_id: str | None = None,
    ) -> None:
        """Push ``type: agent_state`` (thread-safe)."""
        from orchestration.agent_lifecycle import agent_state_frame

        pid = str(agent_provider_id or "").strip()
        if not pid:
            return
        try:
            frame = agent_state_frame(
                pid,
                state,
                reason=reason,
                detail=detail,
                model=model,
                progress=progress,
                question_id=question_id,
            )
        except ValueError:
            return
        self._agent_states[pid] = state
        self.send_threadsafe(frame)

    def emit_agent_states(
        self,
        agent_ids: list[str],
        state: str,
        *,
        reason: str | None = None,
        detail: str | None = None,
        model: str | None = None,
        progress: float | None = None,
        question_id: str | None = None,
    ) -> None:
        for pid in agent_ids:
            self.emit_agent_state(
                pid,
                state,
                reason=reason,
                detail=detail,
                model=model,
                progress=progress,
                question_id=question_id,
            )

    async def send_error(
        self,
        message: str,
        *,
        question_id: str | None = None,
        run_id: str | None = None,
        code: str | None = None,
        phase: str | None = None,
        detail: str | None = None,
    ) -> None:
        payload: dict[str, Any] = {
            "type": "error",
            "message": message,
            "processing": False,
            "phase": phase or "error",
        }
        if code:
            payload["code"] = code
        if detail:
            payload["detail"] = detail
        if question_id:
            payload["question_id"] = question_id
        if run_id:
            payload["run_id"] = run_id
        await self.send(payload)

    def _emit_status(
        self,
        *,
        phase: str,
        processing: bool,
        tag: dict[str, Any],
        message: str | None = None,
        detail: str | None = None,
        agent_provider_id: str | None = None,
        step: int | None = None,
        step_count: int | None = None,
        code: str | None = None,
        also_stderr: bool = True,
        extra: dict[str, Any] | None = None,
    ) -> None:
        from orchestration.run_status import build_status_event

        event = build_status_event(
            phase=phase,
            processing=processing,
            message=message,
            detail=detail,
            agent_provider_id=agent_provider_id,
            step=step,
            step_count=step_count,
            code=code,
            question_id=tag.get("question_id"),
            run_id=tag.get("run_id"),
            extra=extra,
        )
        self._remember_status(event)
        self.send_threadsafe(event)
        if also_stderr:
            self.send_threadsafe(
                {
                    "type": "chunk",
                    "stream": "stderr",
                    "text": f"(engine) {event['message']}\n",
                    **{k: tag[k] for k in ("run_id", "question_id") if k in tag},
                }
            )

    def _emit_status_extra(
        self,
        *,
        phase: str,
        processing: bool,
        tag: dict[str, Any],
        message: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        if extra:
            self._last_queue_extra = dict(extra)
        self._emit_status(
            phase=phase,
            processing=processing,
            tag=tag,
            message=message,
            extra=extra,
        )

    def _remember_status(self, event: dict[str, Any]) -> None:
        phase = str(event.get("phase") or "").strip()
        message = str(event.get("message") or "").strip()
        if phase:
            self._last_phase = phase
        if message:
            self._last_message = message
        if phase != "queued":
            self._last_queue_extra = {}

    def _progress_to_status(self, line: str, tag: dict[str, Any]) -> None:
        """Map a legacy progress line to status + keep stderr chunk for older clients."""
        from orchestration.background_activity import observe_progress, should_emit_status
        from orchestration.run_status import (
            build_status_event,
            is_filtered_progress_line,
            map_progress_line,
        )

        mapped = map_progress_line(line)
        text = str(line or "").strip()
        filtered = is_filtered_progress_line(text)
        try:
            observe_progress(
                text,
                connection_id=self.connection_id,
                app_id=str(tag.get("app_id") or "") or None,
            )
        except Exception:  # noqa: BLE001
            pass
        if filtered:
            return
        message = str((mapped or {}).get("message") or text)
        percent = (mapped or {}).get("percent")
        if mapped and not should_emit_status(
            message, percent=int(percent) if isinstance(percent, int) else None
        ):
            return
        self.send_threadsafe(
            {
                "type": "chunk",
                "stream": "stderr",
                "text": f"(engine) {text}\n",
                **{k: tag[k] for k in ("run_id", "question_id") if k in tag},
            }
        )
        # Intermediate thoughts for Continue (ignored by Reach stdout concatenators).
        if _stream_thoughts_enabled() and mapped:
            thought_text = str(mapped.get("message") or "").strip()
            if not thought_text:
                return
            agent_id = mapped.get("agentProviderId")
            phase = str(mapped.get("phase") or "progress")
            if text.lower().startswith("plan:"):
                phase = "planner"
            self.send_threadsafe(
                {
                    "type": "chunk",
                    "stream": "thought",
                    "text": thought_text if thought_text.endswith("\n") else f"{thought_text}\n",
                    "agentId": agent_id,
                    "phase": phase,
                    **{k: tag[k] for k in ("run_id", "question_id") if k in tag},
                }
            )
        if not mapped:
            return
        extra: dict[str, Any] = {}
        if mapped.get("percent") is not None:
            extra["percent"] = mapped["percent"]
        if mapped.get("model"):
            extra["model"] = mapped["model"]
        event = build_status_event(
            phase=str(mapped.get("phase") or "info"),
            processing=True,
            message=mapped.get("message"),
            detail=mapped.get("detail"),
            agent_provider_id=mapped.get("agentProviderId"),
            step=mapped.get("step"),
            step_count=mapped.get("stepCount"),
            question_id=tag.get("question_id"),
            run_id=tag.get("run_id"),
            extra=extra or None,
        )
        self._remember_status(event)
        self.send_threadsafe(event)

    async def _heartbeat(self, tag: dict[str, Any], started: float) -> None:
        """Emit ``status`` keepalives until cancelled so clients see liveness."""
        from orchestration.run_status import PHASE_INFO, PHASE_QUEUED, build_status_event

        interval = heartbeat_seconds()
        if interval <= 0:
            return
        while True:
            await asyncio.sleep(interval)
            elapsed = time.monotonic() - started
            phase = self._last_phase or PHASE_INFO
            message = self._last_message or "Working…"
            extra: dict[str, Any] = {"heartbeat": True, "elapsedMs": round(elapsed * 1000, 1)}
            if phase == PHASE_QUEUED and self._last_queue_extra:
                extra.update(self._last_queue_extra)
                extra["elapsedMs"] = round(elapsed * 1000, 1)
            await self.send(
                build_status_event(
                    phase=phase,
                    processing=True,
                    message=message,
                    question_id=tag.get("question_id"),
                    run_id=tag.get("run_id"),
                    extra=extra,
                )
            )

    async def _send_stdout_answer(self, answer: str, tag: dict[str, Any]) -> None:
        """Send final answer as one chunk, or many when STREAM_STDOUT is enabled."""
        text = str(answer or "")
        if not text:
            return
        tag_fields = {k: tag[k] for k in ("run_id", "question_id") if k in tag}
        if not _stream_stdout_enabled() or len(text) < 48:
            await self.send({"type": "chunk", "stream": "stdout", "text": text, **tag_fields})
            return
        # Prefer real model streaming when backends support it; otherwise emit
        # small incremental stdout chunks so Continue can type the answer out.
        chunk_size = 24
        for i in range(0, len(text), chunk_size):
            await self.send(
                {
                    "type": "chunk",
                    "stream": "stdout",
                    "text": text[i : i + chunk_size],
                    **tag_fields,
                }
            )
            await asyncio.sleep(0)

    # ---- lifecycle -------------------------------------------------------

    async def serve(self) -> None:
        self._loop = asyncio.get_running_loop()
        await self.ws.accept()
        peercert = peercert_from_scope(self.ws.scope)
        try:
            self.identity = resolve_identity(
                self.ws.headers,
                peercert=peercert,
            )
        except IdentityRequiredError as exc:
            await self.send_error(str(exc))
            await self.ws.close(code=WS_CLOSE_POLICY_VIOLATION)
            return

        from orchestration.session_overlay import (
            custom_tool_sandbox_enabled,
            mcp_tunnel_enabled,
            session_overlay_enabled,
        )
        from orchestration.serve.mtls_ca import is_peercert_revoked, mtls_hello_payload
        from orchestration.speech_capability import speech_hello_payload

        if peercert and is_peercert_revoked(self.tool_root, peercert):
            await self.send_error("client certificate revoked")
            await self.ws.close(code=WS_CLOSE_POLICY_VIOLATION)
            return
        self.peercert = dict(peercert) if peercert else None
        _LIVE_CONNECTIONS.add(self)

        hello: dict[str, Any] = {
            "type": "hello",
            "service": "agentic-orchestration-engine",
            "version": engine_version(),
            "protocol": "engine-ws/1",
            "questionTags": True,
            "sessionOverlay": session_overlay_enabled(),
            "mcpTunnel": mcp_tunnel_enabled(),
            "customToolSandbox": custom_tool_sandbox_enabled(),
            "agentState": True,
            "userName": self.identity.user_name,
            "sessionId": self.identity.session_id,
            "userId": self.identity.user_id,
            "mtls": self.identity.mtls,
        }
        if self.identity.email:
            hello["email"] = self.identity.email
        if self.identity.first_name:
            hello["firstName"] = self.identity.first_name
        if self.identity.last_name:
            hello["lastName"] = self.identity.last_name
        if self.identity.logout_url:
            hello["logoutUrl"] = self.identity.logout_url
        if self.identity.avatar_url:
            hello["avatarUrl"] = self.identity.avatar_url
        speech = speech_hello_payload()
        if speech is not None:
            hello["speech"] = speech
        mtls = mtls_hello_payload(self.tool_root)
        if mtls is not None:
            hello["mtlsInfo"] = mtls
        # The engine's filesystem layout is only useful to a UI on the same host.
        peer = self.ws.client
        if peer is not None and is_loopback_address(getattr(peer, "host", "")):
            hello["toolRoot"] = str(self.tool_root)
        await self.send(hello)
        try:
            while True:
                try:
                    message = await self.ws.receive_json()
                except WebSocketDisconnect:
                    return
                except (ValueError, TypeError):
                    await self.send_error("Invalid JSON message")
                    continue
                if not isinstance(message, dict):
                    await self.send_error("Invalid JSON message")
                    continue
                await self.handle(message)
        finally:
            _LIVE_CONNECTIONS.discard(self)
            await self.shutdown()

    async def shutdown(self) -> None:
        self._deferred.clear()
        if self._overlay_task is not None:
            self._overlay_cancel.set()
            self._overlay_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._overlay_task
            self._overlay_task = None
        if self._metrics_task is not None:
            self._metrics_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._metrics_task
            self._metrics_task = None
        for event in self._run_cancel_events.values():
            event.set()
        for task in list(self._runs):
            task.cancel()
        for task in list(self._runs):
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        self._runs.clear()
        from orchestration.mcp_tunnel import unregister_connection_bridge
        from orchestration.session_overlay import clear_overlay_for_connection

        clear_overlay_for_connection(self.connection_id)
        unregister_connection_bridge(self.connection_id)
        self._cancel_overlay_prepare(force_pull=False)
        if self._overlay_agents:
            from orchestration.agent_lifecycle import (
                AGENT_STATE_DOWN,
                AGENT_STATE_STOPPING,
                overlay_agent_ids,
            )

            ids = overlay_agent_ids(self._overlay_agents)
            self.emit_agent_states(ids, AGENT_STATE_STOPPING, reason="disconnect")
            self.emit_agent_states(ids, AGENT_STATE_DOWN, reason="disconnect")
            self._overlay_agents = []
            self._agent_states.clear()

    # ---- dispatch --------------------------------------------------------

    async def handle(self, message: dict[str, Any]) -> None:
        kind = str(message.get("type") or "").strip()
        if kind in _DEFER_DURING_OVERLAY and self._overlay_task is not None:
            # An overlay registration is still preparing (it may be pulling models).
            # Keep the receive loop free for ``cancel`` / ``ping`` and queue this one.
            if len(self._deferred) >= MAX_DEFERRED_MESSAGES:
                await self.send_error(
                    "Too many messages queued while the session overlay is preparing.",
                    question_id=_question_id(message),
                    code="busy",
                    phase="busy",
                )
                return
            self._deferred.append(message)
            return
        if kind == "session_overlay_register":
            self._overlay_task = asyncio.create_task(self._overlay_register_and_drain(message))
            return
        await self._dispatch(message, kind)

    async def _overlay_register_and_drain(self, message: dict[str, Any]) -> None:
        """Run one overlay registration, then the messages that queued up behind it."""
        try:
            pending: dict[str, Any] | None = message
            while pending is not None:
                kind = str(pending.get("type") or "").strip()
                try:
                    if kind == "session_overlay_register":
                        await self.handle_session_overlay_register(pending)
                    else:
                        await self._dispatch(pending, kind)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 — one bad message must not drop the rest
                    await self.send_error(f"{kind or 'message'} failed: {exc}")
                pending = self._deferred.pop(0) if self._deferred else None
        finally:
            self._overlay_task = None

    async def _dispatch(self, message: dict[str, Any], kind: str) -> None:
        if kind == "ping":
            await self.send({"type": "pong"})
            return
        if kind == "client_hello":
            from orchestration.session_overlay import (
                custom_tool_sandbox_enabled,
                mcp_tunnel_enabled,
                session_overlay_enabled,
            )
            from orchestration.speech_capability import speech_hello_payload

            reply: dict[str, Any] = {
                "type": "hello",
                "resume": bool(message.get("resume")),
                "sessionId": (self.identity.session_id if self.identity else None),
                "sessionOverlay": session_overlay_enabled(),
                "mcpTunnel": mcp_tunnel_enabled(),
                "customToolSandbox": custom_tool_sandbox_enabled(),
                "agentState": True,
            }
            speech = speech_hello_payload()
            if speech is not None:
                reply["speech"] = speech
            await self.send(reply)
            return
        if kind == "host_metrics_subscribe":
            await self.start_host_metrics()
            return
        if kind == "host_metrics_unsubscribe":
            await self.stop_host_metrics()
            return
        if kind == "rate":
            await self.handle_rate(message)
            return
        if kind == "session_overlay_register":
            await self.handle_session_overlay_register(message)
            return
        if kind == "session_overlay_clear":
            await self.handle_session_overlay_clear()
            return
        if kind == "mcp_tunnel_response":
            await self.handle_mcp_tunnel_response(message)
            return
        if kind == "cancel":
            await self.handle_cancel(message)
            return
        if kind == "background_activity_cancel":
            await self.handle_background_activity_cancel()
            return
        if kind in ("chat", "direct_agent"):
            await self.handle_run(message, kind)
            return
        await self.send_error(f"Unknown message type: {kind or '(missing)'}")

    def _resolve_app_id(self, message: dict[str, Any]) -> str:
        """Best-effort app id for any client on this install.

        Order: message appId → session overlay → token appId fields →
        identity user_name/user_id when they look like product app ids.
        """
        from orchestration.llm_usage import looks_like_app_id, resolve_product_app_id

        app_id = message.get("appId")
        if app_id is None:
            app_id = message.get("app_id")
        app_id_s = str(app_id or "").strip()
        if not app_id_s:
            try:
                from orchestration.session_overlay import overlays_for_connection

                for overlay in overlays_for_connection(self.connection_id):
                    if overlay.app_id:
                        app_id_s = str(overlay.app_id).strip()
                        break
            except Exception:  # noqa: BLE001
                pass
        if not app_id_s:
            for key in ("tokenAppId", "token_app_id", "apiAppId", "api_app_id"):
                cand = str(message.get(key) or "").strip()
                if cand:
                    app_id_s = cand
                    break
        user_name = ""
        user_id = ""
        if self.identity is not None:
            user_name = str(self.identity.user_name or "").strip()
            user_id = str(self.identity.user_id or "").strip()
            if not app_id_s:
                for cand in (user_name, user_id):
                    if looks_like_app_id(cand):
                        app_id_s = cand
                        break
        return resolve_product_app_id(app_id_s, user_name, user_id)

    async def handle_session_overlay_register(self, message: dict[str, Any]) -> None:
        from orchestration.mcp_tunnel import register_connection_bridge
        from orchestration.session_overlay import (
            SessionOverlayDeniedError,
            SessionOverlayError,
            clear_overlay,
            register_overlay,
        )
        from orchestration.session_overlay_runtime import (
            ensure_session_overlay_detection_models,
            ensure_session_overlay_ollama_models,
        )

        if self.identity is None:
            await self.send_error("identity required for session_overlay_register")
            return
        ttl_raw = message.get("ttlSeconds")
        if ttl_raw is None:
            ttl_raw = message.get("ttl_seconds")
        try:
            ttl = float(ttl_raw) if ttl_raw is not None else None
        except (TypeError, ValueError):
            await self.send_error("ttlSeconds must be a number")
            return
        app_id = message.get("appId")
        if app_id is None:
            app_id = message.get("app_id")
        try:
            overlay = register_overlay(
                user_id=self.identity.user_id,
                session_id=self.identity.session_id,
                connection_id=self.connection_id,
                app_id=str(app_id or ""),
                agents=message.get("agents") if isinstance(message.get("agents"), list) else [],
                mcps=message.get("mcps") if isinstance(message.get("mcps"), list) else [],
                skills=message.get("skills") if isinstance(message.get("skills"), list) else [],
                env=message.get("env") if isinstance(message.get("env"), dict) else message.get("secrets"),
                allowed_agent_provider_ids=(
                    message.get("allowedAgentProviderIds")
                    if message.get("allowedAgentProviderIds") is not None
                    else message.get("allowed_agent_provider_ids")
                ),
                allowed_mcp_provider_ids=(
                    message.get("allowedMcpProviderIds")
                    if message.get("allowedMcpProviderIds") is not None
                    else message.get("allowed_mcp_provider_ids")
                ),
                allowed_skill_ids=(
                    message.get("allowedSkillIds")
                    if message.get("allowedSkillIds") is not None
                    else message.get("allowed_skill_ids")
                ),
                default_priority=(
                    message.get("defaultPriority")
                    if message.get("defaultPriority") is not None
                    else message.get("default_priority")
                ),
                max_queue_priority=(
                    message.get("maxQueuePriority")
                    if message.get("maxQueuePriority") is not None
                    else message.get("max_queue_priority")
                ),
                queue_quota=(
                    message.get("queueQuota")
                    if message.get("queueQuota") is not None
                    else message.get("queue_quota")
                ),
                ttl_seconds=ttl,
                catalog_root=self.tool_root,
                client_ip=self.client_ip,
            )
        except SessionOverlayDeniedError as exc:
            await self.send(
                {
                    "type": "session_overlay_denied",
                    "error": exc.error,
                    "message": str(exc),
                }
            )
            return
        except SessionOverlayError as exc:
            await self.send_error(str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            await self.send_error(f"session_overlay_register failed: {exc}")
            return

        def progress(line: str) -> None:
            self._progress_to_status(line, {})
            from orchestration.agent_lifecycle import (
                AGENT_STATE_PULLING,
                looks_like_ollama_pull_line,
                ollama_agent_ids_for_model,
                parse_pull_progress,
            )

            if not looks_like_ollama_pull_line(line):
                return
            model = None
            lower = line.casefold()
            for entry in self._overlay_agents:
                mid = str(entry.get("model") or "").removeprefix("ollama/").strip()
                if mid and mid.casefold() in lower:
                    model = mid
                    break
            ids = (
                ollama_agent_ids_for_model(self._overlay_agents, model)
                if model
                else [
                    str(e.get("id") or "").strip()
                    for e in self._overlay_agents
                    if str(e.get("type") or "").lower() == "ollama"
                    and str(e.get("id") or "").strip()
                ]
            )
            self.emit_agent_states(
                ids,
                AGENT_STATE_PULLING,
                reason="ollama_pull",
                model=model,
                detail=line[:200],
                progress=parse_pull_progress(line),
            )

        def on_lifecycle(event: str, data: dict[str, Any]) -> None:
            from orchestration.agent_lifecycle import (
                AGENT_STATE_LOADING,
                AGENT_STATE_PULLING,
                ollama_agent_ids_for_model,
            )

            model = str((data or {}).get("model") or "")
            ids = ollama_agent_ids_for_model(self._overlay_agents, model)
            if not ids:
                return
            if event == "pulling":
                self.emit_agent_states(
                    ids,
                    AGENT_STATE_PULLING,
                    reason=str((data or {}).get("reason") or "ollama_pull"),
                    model=model,
                    detail=f"pulling {model}",
                )
            elif event == "loading":
                self.emit_agent_states(
                    ids,
                    AGENT_STATE_LOADING,
                    reason=str((data or {}).get("reason") or "vram_warmup"),
                    model=model,
                    detail=f"loading {model} into VRAM",
                )

        self._overlay_cancel.clear()
        self._overlay_preparing = True
        self._overlay_agents = list(overlay.agents)
        from orchestration.agent_lifecycle import AGENT_STATE_STARTING, overlay_agent_ids

        self.emit_agent_states(
            overlay_agent_ids(overlay.agents),
            AGENT_STATE_STARTING,
            reason="overlay_register",
        )
        from orchestration.background_activity import clear_activity, set_activity
        from orchestration.progress_sink import progress_callback
        from agent_providers.ollama_provider import OllamaPullCancelled

        set_activity(
            kind="overlay_prepare",
            message="Preparing session overlay…",
            connection_id=self.connection_id,
            app_id=str(overlay.app_id or ""),
        )
        self._emit_status(
            phase="preparing",
            processing=True,
            tag={},
            message="Preparing session overlay…",
        )
        heartbeat = asyncio.create_task(self._heartbeat({}, time.monotonic()))
        try:
            with progress_callback(progress):
                await asyncio.to_thread(
                    ensure_session_overlay_ollama_models,
                    overlay.agents,
                    on_progress=progress,
                    cancel_event=self._overlay_cancel,
                    connection_id=self.connection_id,
                    on_lifecycle=on_lifecycle,
                )
                await asyncio.to_thread(
                    ensure_session_overlay_detection_models,
                    overlay.agents,
                    on_progress=progress,
                    on_lifecycle=on_lifecycle,
                )
        except OllamaPullCancelled as exc:
            clear_overlay(
                user_id=self.identity.user_id,
                session_id=self.identity.session_id,
                connection_id=self.connection_id,
            )
            clear_activity(connection_id=self.connection_id)
            from orchestration.agent_lifecycle import AGENT_STATE_DOWN, overlay_agent_ids

            self.emit_agent_states(
                overlay_agent_ids(overlay.agents),
                AGENT_STATE_DOWN,
                reason="cancelled",
                detail=str(exc),
            )
            await self.send_error(str(exc), code="cancelled", phase="cancelled")
            return
        except Exception as exc:  # noqa: BLE001
            clear_overlay(
                user_id=self.identity.user_id,
                session_id=self.identity.session_id,
                connection_id=self.connection_id,
            )
            clear_activity(connection_id=self.connection_id)
            from orchestration.agent_lifecycle import AGENT_STATE_DOWN, overlay_agent_ids

            reason = "ollama_unreachable" if "not reachable" in str(exc).casefold() else "ensure_failed"
            self.emit_agent_states(
                overlay_agent_ids(overlay.agents),
                AGENT_STATE_DOWN,
                reason=reason,
                detail=str(exc) or exc.__class__.__name__,
            )
            await self.send_error(str(exc) or exc.__class__.__name__)
            return
        finally:
            self._overlay_preparing = False
            heartbeat.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await heartbeat

        if overlay.mcps:
            register_connection_bridge(self.connection_id, self.send_threadsafe)
        else:
            from orchestration.mcp_tunnel import unregister_connection_bridge

            unregister_connection_bridge(self.connection_id)

        clear_activity(connection_id=self.connection_id)
        from orchestration.agent_lifecycle import AGENT_STATE_READY, overlay_agent_ids

        self.emit_agent_states(
            overlay_agent_ids(overlay.agents),
            AGENT_STATE_READY,
            reason="overlay_ack",
        )
        await self.send(
            {
                "type": "session_overlay_ack",
                "agentIds": [str(e.get("id")) for e in overlay.agents],
                "mcpIds": [str(e.get("id")) for e in overlay.mcps],
                "skillIds": [str(e.get("id")) for e in overlay.skills],
                "envKeys": sorted(overlay.env.keys()),
                "allowedAgentProviderIds": list(overlay.allowed_agent_provider_ids),
                "allowedMcpProviderIds": list(overlay.allowed_mcp_provider_ids),
                "allowedSkillIds": list(overlay.allowed_skill_ids),
                "expiresAt": overlay.expires_at,
            }
        )

    async def handle_session_overlay_clear(self) -> None:
        from orchestration.mcp_tunnel import unregister_connection_bridge
        from orchestration.session_overlay import clear_overlay

        if self.identity is None:
            await self.send_error("identity required for session_overlay_clear")
            return
        clear_overlay(
            user_id=self.identity.user_id,
            session_id=self.identity.session_id,
            connection_id=self.connection_id,
        )
        unregister_connection_bridge(self.connection_id)
        self._cancel_overlay_prepare(force_pull=False)
        if self._overlay_agents:
            from orchestration.agent_lifecycle import (
                AGENT_STATE_DOWN,
                AGENT_STATE_STOPPING,
                overlay_agent_ids,
            )

            ids = overlay_agent_ids(self._overlay_agents)
            self.emit_agent_states(ids, AGENT_STATE_STOPPING, reason="overlay_clear")
            self.emit_agent_states(ids, AGENT_STATE_DOWN, reason="overlay_clear")
            self._overlay_agents = []
        await self.send({"type": "session_overlay_cleared"})

    async def handle_mcp_tunnel_response(self, message: dict[str, Any]) -> None:
        from orchestration.mcp_tunnel import deliver_tunnel_response

        if not deliver_tunnel_response(self.connection_id, message):
            await self.send_error(
                "unknown or expired mcp_tunnel_response requestId "
                "(or tunnel owned by another connection)"
            )

    def _clear_connection_activity(self) -> None:
        if self._overlay_preparing:
            return
        try:
            from orchestration.background_activity import clear_activity

            clear_activity(connection_id=self.connection_id)
        except Exception:  # noqa: BLE001
            pass

    def _cancel_overlay_prepare(self, *, force_pull: bool) -> bool:
        from agent_providers.ollama_provider import cancel_active_ollama_pull
        from orchestration.background_activity import clear_activity

        preparing = self._overlay_preparing
        self._overlay_cancel.set()
        pulled = cancel_active_ollama_pull(
            connection_id=self.connection_id,
            force=force_pull,
        )
        if preparing or pulled or force_pull:
            clear_activity(connection_id=None if force_pull else self.connection_id)
        return preparing or pulled

    async def handle_background_activity_cancel(self) -> None:
        cancelled = self._cancel_overlay_prepare(force_pull=True)
        await self.send(
            {
                "type": "status",
                "processing": False,
                "phase": "cancelled",
                "message": "Background work cancelled." if cancelled else "No background download to cancel.",
                "code": "cancelled" if cancelled else "not_found",
            }
        )

    async def handle_cancel(self, message: dict[str, Any]) -> None:
        """Cancel one in-flight run by questionId, or overlay prepare / active pull."""
        question_id = _question_id(message)
        target = str(message.get("target") or "").strip().lower()
        if target in ("overlay", "background", "pull", "model_pull") or (
            not question_id and self._overlay_preparing
        ):
            cancelled = self._cancel_overlay_prepare(force_pull=target in ("background", "pull", "model_pull"))
            await self.send(
                {
                    "type": "status",
                    "processing": False,
                    "phase": "cancelled",
                    "message": "Cancelled." if cancelled else "No in-flight overlay prepare.",
                    "code": "cancelled" if cancelled else "not_found",
                    **({"question_id": question_id} if question_id else {}),
                }
            )
            if question_id:
                task = self._runs_by_question.get(question_id)
                if task is not None and not task.done():
                    event = self._run_cancel_events.get(question_id)
                    if event is not None:
                        event.set()
                    task.cancel()
            return
        if not question_id:
            if self._overlay_preparing:
                self._cancel_overlay_prepare(force_pull=False)
                await self.send(
                    {
                        "type": "status",
                        "processing": False,
                        "phase": "cancelled",
                        "message": "Cancelled.",
                        "code": "cancelled",
                    }
                )
                return
            await self.send_error(
                "cancel requires questionId",
                code="invalid_request",
            )
            return
        task = self._runs_by_question.get(question_id)
        if task is None or task.done():
            if self._overlay_preparing:
                self._cancel_overlay_prepare(force_pull=False)
                await self.send(
                    {
                        "type": "status",
                        "processing": False,
                        "phase": "cancelled",
                        "message": "Cancelled.",
                        "code": "cancelled",
                        "question_id": question_id,
                    }
                )
                return
            await self.send(
                {
                    "type": "status",
                    "processing": False,
                    "phase": "cancelled",
                    "message": "No in-flight run for that questionId.",
                    "code": "not_found",
                    "question_id": question_id,
                }
            )
            return
        self._cancel_overlay_prepare(force_pull=False)
        event = self._run_cancel_events.get(question_id)
        if event is not None:
            event.set()
        task.cancel()

    async def handle_rate(self, message: dict[str, Any]) -> None:
        from orchestration.learning_store import enqueue_user_rating

        fingerprint = (
            str(message.get("attachmentFingerprint") or message.get("mcpFingerprint") or "none").strip()
            or "none"
        )
        session_slug = resolve_request_session_id(self.identity, message.get("sessionId"))
        try:
            enqueue_user_rating(
                self.tool_root,
                {
                    "session_slug": session_slug,
                    "provider_id": str(message.get("providerId") or ""),
                    "attachment_fingerprint": fingerprint,
                    "mcp_fingerprint": fingerprint,
                    "task_tag": str(message.get("taskTag") or "general"),
                    "rating": message.get("rating"),
                },
                user_id=self.identity.user_id if self.identity else None,
            )
        except Exception as exc:  # noqa: BLE001
            await self.send_error(f"Failed to record rating: {exc}")
            return
        await self.send({"type": "rated", "ok": True})

    # ---- host metrics ----------------------------------------------------

    async def start_host_metrics(self) -> None:
        if self._metrics_task is not None and not self._metrics_task.done():
            return
        self._metrics_task = asyncio.create_task(self._push_host_metrics())

    async def stop_host_metrics(self) -> None:
        if self._metrics_task is None:
            return
        self._metrics_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._metrics_task
        self._metrics_task = None

    async def _push_host_metrics(self) -> None:
        from orchestration.host_metrics import host_metrics_push_ms, sample_host_metrics

        interval = host_metrics_push_ms() / 1000.0
        try:
            while True:
                metrics = await asyncio.to_thread(sample_host_metrics)
                await self.send({"type": "host_metrics", **metrics})
                await asyncio.sleep(interval)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            await self.send_error(f"host metrics stopped: {exc}")

    # ---- runs ------------------------------------------------------------

    async def handle_run(self, message: dict[str, Any], kind: str) -> None:
        question_id = _question_id(message)
        text = str(message.get("text") or "").strip()
        if not text:
            await self.send_error(
                "Empty message",
                question_id=question_id,
                code="invalid_request",
            )
            return
        try:
            images = _reach_images(message)
        except ValueError as exc:
            await self.send_error(
                str(exc),
                question_id=question_id,
                code=getattr(exc, "code", "invalid_images"),
            )
            return
        if question_id is None and (self._busy or self._untagged_workers > 0):
            from orchestration.execution_queue import execution_queue_enabled

            if not execution_queue_enabled():
                await self.send_error(
                    "A run is already in progress for this connection.",
                    code="busy",
                    phase="busy",
                )
                return
        if (
            question_id is not None
            and max(len(self._runs), self._live_workers) >= max_concurrent_runs()
        ):
            from orchestration.execution_queue import execution_queue_enabled

            if not execution_queue_enabled():
                await self.send_error(
                    f"Too many concurrent runs (limit {max_concurrent_runs()}); retry shortly.",
                    question_id=question_id,
                    code="busy",
                    phase="busy",
                )
                return
        if question_id is None:
            self._busy = True
        if question_id is not None:
            self._run_cancel_events[question_id] = threading.Event()
        task = asyncio.create_task(self._run(message, kind, text, question_id, images))
        self._runs.add(task)

        def _done(t: asyncio.Task[None], *, qid: str | None = question_id) -> None:
            self._runs.discard(t)
            if qid and self._runs_by_question.get(qid) is t:
                self._runs_by_question.pop(qid, None)
                self._run_cancel_events.pop(qid, None)

        if question_id is not None:
            self._runs_by_question[question_id] = task
        task.add_done_callback(_done)

    async def _run(
        self,
        message: dict[str, Any],
        kind: str,
        text: str,
        question_id: str | None,
        images: list[Any] | None = None,
    ) -> None:
        from orchestration.direct_agent import DirectAgentEmptyAnswerError, DirectAgentFormatError
        from orchestration.metrics import record_run_end
        from orchestration.run_store import new_run_id
        from orchestration.structured_logging import emit_log

        started = time.monotonic()
        run_id = new_run_id()
        cancel_event = (
            self._run_cancel_events.get(question_id)
            if question_id is not None
            else threading.Event()
        )
        if cancel_event is None:
            cancel_event = threading.Event()
        tag: dict[str, Any] = {"run_id": run_id}
        if question_id:
            tag["question_id"] = question_id
        response_format = message.get("responseFormat") or message.get("response_format")
        if isinstance(response_format, dict):
            tag["responseFormat"] = response_format
        agent_provider_id = str(
            message.get("agent_provider_id") or message.get("agentProviderId") or ""
        ).strip()
        if not agent_provider_id:
            selected = message.get("selectedAgentProviderIds")
            if selected is None:
                selected = message.get("selected_agent_provider_ids")
            if isinstance(selected, list) and selected:
                agent_provider_id = str(selected[0] or "").strip()
        log_extra = {"question_id": question_id} if question_id else None
        emit_log(
            f"engine {kind} start",
            run_id=run_id,
            component="engine",
            extra=log_extra,
        )
        if kind == "direct_agent" and agent_provider_id:
            from orchestration.agent_lifecycle import AGENT_STATE_BUSY

            self.emit_agent_state(
                agent_provider_id,
                AGENT_STATE_BUSY,
                reason="direct_agent",
                question_id=question_id,
            )
        app_id_s = self._resolve_app_id(message)
        token_id_s = str(
            message.get("tokenId") or message.get("token_id") or ""
        ).strip()
        user_id_s = self.identity.user_id if self.identity else ""
        user_name_s = self.identity.user_name if self.identity else ""
        usage_tokens: list[Any] = []
        try:
            from orchestration.llm_usage import bind_usage_context
            from orchestration.tool_trace import apply_tool_call_trace_wrap

            apply_tool_call_trace_wrap()
            usage_tokens = bind_usage_context(
                tool_root=self.tool_root,
                run_id=run_id,
                user_id=user_id_s,
                user_name=user_name_s,
                app_id=app_id_s,
                client_ip=self.client_ip or "",
                token_id=token_id_s,
            )
            try:
                from agent_providers.ollama_provider import reset_llm_call_index

                reset_llm_call_index()
            except Exception:  # noqa: BLE001
                pass
        except Exception:  # noqa: BLE001
            usage_tokens = []
        try:
            from orchestration.app_prefs import effective_run_mode, get_app_prefs
            from orchestration.run_trace import append_run_event

            prefs = get_app_prefs(self.tool_root, app_id_s) if kind == "chat" else {}
            sticky_dynamic = bool(prefs.get("dynamicPlanning")) if kind == "chat" else False
            if kind == "chat":
                run_mode = effective_run_mode(
                    message.get("runMode") or message.get("run_mode"),
                    prefs,
                    fallback="dynamic",
                )
                # Engine chat always runs the dynamic planner path.
                dynamic_planning = True
            elif kind == "direct_agent":
                run_mode = "direct"
                dynamic_planning = False
            else:
                run_mode = None
                dynamic_planning = None

            from orchestration.run_trace import clip_exchange_text

            client_prompt = clip_exchange_text(text)
            append_run_event(
                self.tool_root,
                run_id,
                "request_start",
                actor="engine",
                message=kind,
                detail={
                    "mode": kind,
                    "runMode": run_mode,
                    "dynamicPlanning": dynamic_planning,
                    "dynamicPlanningSticky": sticky_dynamic if kind == "chat" else None,
                    "question_id": question_id,
                    "preview": (text[:120] + ("…" if len(text) > 120 else "")),
                    "client_prompt": client_prompt or None,
                    "client_ip": self.client_ip or None,
                    "app_id": app_id_s or None,
                    "user_id": user_id_s or None,
                    "user_name": user_name_s or None,
                    "token_id": token_id_s or None,
                },
            )
        except Exception:  # noqa: BLE001
            pass
        try:
            await self.send(
                {"type": "preflight", "status": "done", "message": "Engine warm.", **tag}
            )
            await self.send(
                {
                    "type": "run_start",
                    "mode": kind,
                    "text": text,
                    "processing": True,
                    **tag,
                }
            )
            self._last_phase = "starting"
            self._last_message = "Starting your request…"
            await self.send(
                {
                    "type": "status",
                    "processing": True,
                    "phase": "starting",
                    "message": "Starting your request…",
                    **{k: tag[k] for k in ("run_id", "question_id") if k in tag},
                }
            )
            heartbeat = asyncio.create_task(self._heartbeat(tag, started))
            run_task = asyncio.current_task()
            try:
                from orchestration.execution_queue import (
                    register_preempt_hook,
                    unregister_preempt_hook,
                )

                def _preempt_run(_run_id: str) -> None:
                    if run_task is not None and not run_task.done() and self._loop is not None:
                        cancel_event.set()
                        self._loop.call_soon_threadsafe(run_task.cancel)

                register_preempt_hook(run_id, _preempt_run)
                try:
                    answer = await asyncio.to_thread(
                        self._execute_tracked,
                        question_id is None,
                        message,
                        kind,
                        text,
                        tag,
                        run_id,
                        images or [],
                        cancel_event,
                    )
                except Exception as exc:  # noqa: BLE001
                    if cancel_event.is_set() and _is_run_cancelled(exc):
                        # The worker noticed the cancel event before the task did.
                        raise asyncio.CancelledError() from exc
                    raise
                finally:
                    unregister_preempt_hook(run_id)
            finally:
                heartbeat.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await heartbeat
            self._emit_status(
                phase="preparing_response",
                processing=True,
                tag=tag,
                message="Preparing the response…",
            )
            if answer:
                await self._send_stdout_answer(answer, tag)
            elapsed_ms = round((time.monotonic() - started) * 1000, 1)
            await self.send(
                {
                    "type": "status",
                    "processing": False,
                    "phase": "done",
                    "message": "Done.",
                    **{k: tag[k] for k in ("run_id", "question_id") if k in tag},
                }
            )
            await self.send(
                {
                    "type": "run_end",
                    "ok": True,
                    "exitCode": 0,
                    "elapsedMs": elapsed_ms,
                    "processing": False,
                    **tag,
                }
            )
            emit_log(
                f"engine {kind} end",
                run_id=run_id,
                component="engine",
                extra=log_extra,
            )
            try:
                from orchestration.run_trace import append_run_event, clip_exchange_text

                final_response = clip_exchange_text(answer)
                append_run_event(
                    self.tool_root,
                    run_id,
                    "run_end",
                    actor="engine",
                    message="ok",
                    detail={
                        "exit_code": 0,
                        "chars": len(str(answer or "")),
                        "final_response": final_response or None,
                    },
                )
            except Exception:  # noqa: BLE001
                pass
            try:
                record_run_end(ok=True, elapsed_ms=elapsed_ms)
            except Exception:  # noqa: BLE001
                pass
            self._clear_connection_activity()
        except asyncio.CancelledError:
            cancel_event.set()
            elapsed_ms = round((time.monotonic() - started) * 1000, 1)
            from orchestration.execution_queue import cancel_run_queue

            cancel_run_queue(run_id)
            preempted = getattr(asyncio.current_task(), "_preempted", False)
            if preempted:
                await self.send(
                    {
                        "type": "status",
                        "processing": False,
                        "phase": "preempted",
                        "message": "Stopped to free capacity for a higher-priority request.",
                        "code": "queue_preempted",
                        **{k: tag[k] for k in ("run_id", "question_id") if k in tag},
                    }
                )
            else:
                await self.send(
                    {
                        "type": "status",
                        "processing": False,
                        "phase": "cancelled",
                        "message": "Cancelled.",
                        "code": "cancelled",
                        **{k: tag[k] for k in ("run_id", "question_id") if k in tag},
                    }
                )
            await self.send(
                {
                    "type": "run_end",
                    "ok": False,
                    "exitCode": 130,
                    "error": "Cancelled.",
                    "code": "queue_preempted" if preempted else "cancelled",
                    "elapsedMs": elapsed_ms,
                    "processing": False,
                    **tag,
                }
            )
            emit_log(
                f"engine {kind} cancelled",
                run_id=run_id,
                component="engine",
                extra=log_extra,
            )
            try:
                record_run_end(ok=False, elapsed_ms=elapsed_ms)
            except Exception:  # noqa: BLE001
                pass
            self._clear_connection_activity()
            return
        except (DirectAgentFormatError, DirectAgentEmptyAnswerError) as exc:
            from orchestration.run_status import error_code_for_exception, friendly_error_message

            err_code = error_code_for_exception(exc)
            friendly = friendly_error_message(exc)
            if getattr(exc, "raw", None):
                await self.send({"type": "chunk", "stream": "stdout", "text": exc.raw, **tag})
            await self.send(
                {
                    "type": "status",
                    "processing": False,
                    "phase": "error",
                    "message": friendly,
                    "detail": exc.message,
                    "code": err_code,
                    **{k: tag[k] for k in ("run_id", "question_id") if k in tag},
                }
            )
            await self.send_error(
                friendly,
                question_id=question_id,
                run_id=run_id,
                code=err_code,
                detail=exc.message,
            )
            elapsed_ms = round((time.monotonic() - started) * 1000, 1)
            await self.send(
                {
                    "type": "run_end",
                    "ok": False,
                    "exitCode": 0,
                    "error": friendly,
                    "detail": exc.message,
                    "code": err_code,
                    "text": getattr(exc, "raw", None),
                    "elapsedMs": elapsed_ms,
                    "processing": False,
                    **tag,
                }
            )
            emit_log(
                f"engine {kind} error: {exc.message}",
                level="error",
                run_id=run_id,
                component="engine",
                extra=log_extra,
            )
            try:
                from orchestration.run_trace import append_run_event

                append_run_event(
                    self.tool_root,
                    run_id,
                    "run_error",
                    actor="engine",
                    message=str(exc.message)[:500],
                )
            except Exception:  # noqa: BLE001
                pass
            try:
                record_run_end(ok=False, elapsed_ms=elapsed_ms)
            except Exception:  # noqa: BLE001
                pass
        except Exception as exc:  # noqa: BLE001
            from orchestration.run_status import error_code_for_exception, friendly_error_message

            err_code = error_code_for_exception(exc)
            friendly = friendly_error_message(exc)
            err_msg = str(exc) or exc.__class__.__name__
            await self.send(
                {
                    "type": "status",
                    "processing": False,
                    "phase": "error",
                    "message": friendly,
                    "detail": err_msg,
                    "code": err_code,
                    **{k: tag[k] for k in ("run_id", "question_id") if k in tag},
                }
            )
            await self.send_error(
                friendly,
                question_id=question_id,
                run_id=run_id,
                code=err_code,
                detail=err_msg,
            )
            elapsed_ms = round((time.monotonic() - started) * 1000, 1)
            await self.send(
                {
                    "type": "run_end",
                    "ok": False,
                    "exitCode": 1,
                    "error": friendly,
                    "detail": err_msg,
                    "code": err_code,
                    "elapsedMs": elapsed_ms,
                    "processing": False,
                    **tag,
                }
            )
            emit_log(
                f"engine {kind} error: {err_msg}",
                level="error",
                run_id=run_id,
                component="engine",
                extra=log_extra,
            )
            try:
                record_run_end(ok=False, elapsed_ms=elapsed_ms)
            except Exception:  # noqa: BLE001
                pass
        finally:
            self._clear_connection_activity()
            if question_id is None:
                self._busy = False
            if kind == "direct_agent" and agent_provider_id:
                from orchestration.agent_lifecycle import AGENT_STATE_READY

                # Overlay still owns the agent → ready; otherwise leave prior state.
                if agent_provider_id in {
                    str(e.get("id") or "").strip() for e in self._overlay_agents
                } or self._agent_states.get(agent_provider_id) == "busy":
                    self.emit_agent_state(
                        agent_provider_id,
                        AGENT_STATE_READY,
                        reason="run_end",
                        question_id=question_id,
                    )
            try:
                from orchestration.llm_usage import reset_usage_context

                reset_usage_context(usage_tokens)
            except Exception:  # noqa: BLE001
                pass

    def _execute_tracked(self, untagged: bool, *args: Any) -> str:
        """``_execute`` plus live-worker accounting (see ``_live_workers``)."""
        with self._worker_lock:
            self._live_workers += 1
            if untagged:
                self._untagged_workers += 1
        try:
            return self._execute(*args)
        finally:
            with self._worker_lock:
                self._live_workers -= 1
                if untagged:
                    self._untagged_workers -= 1

    def _priority_cap(self, app_id: str, overlay_cap: int | None) -> int | None:
        """Operator ceiling on client-requested queue priority (stricter of the two)."""
        from orchestration.app_prefs import operator_queue_policy

        user_id = "local"
        if self.identity is not None and not self.identity.local:
            user_id = self.identity.user_id or "identified"
        operator_cap = operator_queue_policy(self.tool_root, app_id, user_id=user_id).get(
            "maxQueuePriority"
        )
        caps = [c for c in (overlay_cap, operator_cap) if c is not None]
        return min(caps) if caps else None

    def _execute(
        self,
        message: dict[str, Any],
        kind: str,
        text: str,
        tag: dict[str, Any],
        run_id: str,
        images: list[Any] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> str:
        """Blocking engine call; runs in a worker thread."""
        from orchestration.cloud_anonymize import run_token_map
        from orchestration.llm_usage import bind_usage_context, reset_usage_context
        from orchestration.session_overlay import overlay_run_context
        from orchestration.tool_trace import apply_tool_call_trace_wrap

        # asyncio.to_thread does not inherit the event-loop contextvars — re-bind here.
        app_id = self._resolve_app_id(message)
        token_id = message.get("tokenId") or message.get("token_id") or ""
        _enter_run_env(
            {
                "AGENTIC_RUN_ID": str(run_id),
                "AGENTIC_TOOL_ROOT": str(self.tool_root),
                "AGENTIC_APP_ID": str(app_id or ""),
                "AGENTIC_CLIENT_IP": str(self.client_ip or ""),
                "AGENTIC_USER_ID": str(self.identity.user_id if self.identity else ""),
                "AGENTIC_USER_NAME": str(
                    (self.identity.user_name if self.identity else "") or ""
                ),
                "AGENTIC_API_TOKEN_ID": str(token_id or ""),
            }
        )
        usage_tokens = bind_usage_context(
            tool_root=self.tool_root,
            run_id=run_id,
            user_id=self.identity.user_id if self.identity else "",
            user_name=self.identity.user_name if self.identity else "",
            app_id=str(app_id or ""),
            client_ip=self.client_ip or "",
            token_id=str(token_id or ""),
        )
        try:
            from agent_providers.ollama_provider import reset_llm_call_index

            reset_llm_call_index()
        except Exception:  # noqa: BLE001
            pass
        try:
            apply_tool_call_trace_wrap()
        except Exception:  # noqa: BLE001
            pass
        try:
            user_id = self.identity.user_id if self.identity else None
            identity_session = self.identity.session_id if self.identity else ""
            requested_session = message.get("sessionId")
            # Overlays are keyed by (user, session) and already user-scoped. Stored
            # session state uses a slug bound to the caller, so naming another
            # user's session id never reaches that user's history.
            overlay_session = (
                normalize_requested_session_id(requested_session) or identity_session
            )
            session_slug = resolve_request_session_id(self.identity, requested_session)
            with overlay_run_context(
                user_id=user_id or "",
                session_id=overlay_session,
                connection_id=self.connection_id,
            ), run_token_map() as restore:
                return restore(
                    self._execute_inner(
                        message,
                        kind,
                        text,
                        tag,
                        user_id,
                        session_slug,
                        run_id,
                        images or [],
                        cancel_event,
                    )
                )
        finally:
            reset_usage_context(usage_tokens)
            _exit_run_env()

    def _execute_inner(
        self,
        message: dict[str, Any],
        kind: str,
        text: str,
        tag: dict[str, Any],
        user_id: str | None,
        session_slug: str,
        run_id: str,
        images: list[Any] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> str:
        if images:
            agent_provider_id = str(
                message.get("agent_provider_id") or message.get("agentProviderId") or ""
            ).strip()
            selected = message.get("selectedAgentProviderIds")
            if selected is None:
                selected = message.get("selected_agent_provider_ids")
            if not agent_provider_id and isinstance(selected, list) and selected:
                agent_provider_id = str(selected[0] or "").strip()
            if agent_provider_id:
                from orchestration.direct_agent import load_agent_entry
                from orchestration.dynamic_run import catalog_paths
                from orchestration.object_detection_runtime import is_object_detection_entry

                paths = catalog_paths(self.tool_root)
                try:
                    entry = load_agent_entry(
                        agent_provider_id=agent_provider_id,
                        catalog_path=paths.agent_providers,
                    )
                except (LookupError, FileNotFoundError, OSError, ValueError):
                    # Missing/unknown catalog → vision path (prior behavior).
                    entry = None
                if entry is not None and is_object_detection_entry(entry):
                    return self._execute_detection(
                        message, kind, text, tag, run_id, images, entry
                    )
                from orchestration.video_generation_runtime import is_video_generation_entry

                if entry is not None and is_video_generation_entry(entry):
                    return self._execute_video_generation(
                        message,
                        kind,
                        text,
                        tag,
                        run_id,
                        entry,
                        cancel_event=cancel_event,
                    )
            return self._execute_multimodal(message, kind, text, tag, run_id, images)
        # Text-only video_generation (t2v) — beside detection, not inside images branch.
        agent_provider_id = str(
            message.get("agent_provider_id") or message.get("agentProviderId") or ""
        ).strip()
        selected = message.get("selectedAgentProviderIds")
        if selected is None:
            selected = message.get("selected_agent_provider_ids")
        if not agent_provider_id and isinstance(selected, list) and selected:
            agent_provider_id = str(selected[0] or "").strip()
        if agent_provider_id and kind in ("direct_agent", "chat"):
            from orchestration.direct_agent import load_agent_entry
            from orchestration.dynamic_run import catalog_paths
            from orchestration.stt_runtime import is_stt_entry
            from orchestration.tts_runtime import is_tts_entry
            from orchestration.video_generation_runtime import is_video_generation_entry

            paths = catalog_paths(self.tool_root)
            try:
                entry = load_agent_entry(
                    agent_provider_id=agent_provider_id,
                    catalog_path=paths.agent_providers,
                )
            except (LookupError, FileNotFoundError, OSError, ValueError):
                entry = None
            if entry is not None and is_video_generation_entry(entry):
                return self._execute_video_generation(
                    message,
                    kind,
                    text,
                    tag,
                    run_id,
                    entry,
                    cancel_event=cancel_event,
                )
            if entry is not None and is_tts_entry(entry):
                return self._execute_managed_speech(
                    message, kind, text, tag, run_id, entry, mode="tts"
                )
            if entry is not None and is_stt_entry(entry):
                return self._execute_managed_speech(
                    message, kind, text, tag, run_id, entry, mode="stt"
                )
        return self._execute_text(
            message,
            kind,
            text,
            tag,
            user_id,
            session_slug,
            run_id,
            cancel_event=cancel_event,
        )

    def _execute_detection(
        self,
        message: dict[str, Any],
        kind: str,
        text: str,
        tag: dict[str, Any],
        run_id: str,
        images: list[Any],
        entry: dict[str, Any],
    ) -> str:
        """Object-detection turn: typed boxes JSON, no VLM."""
        from orchestration.object_detection_runtime import run_object_detection
        from orchestration.structured_logging import emit_log

        del message, text
        agent_provider_id = str(entry.get("id") or "").strip()
        emit_log(
            f"engine {kind} detection start images={len(images)}",
            run_id=run_id,
            component="engine",
            extra={"question_id": tag["question_id"]} if tag.get("question_id") else None,
        )
        try:
            from orchestration.run_trace import append_run_event

            append_run_event(
                self.tool_root,
                run_id,
                "agent_start",
                actor="engine",
                message=agent_provider_id or "object_detection",
                detail={
                    "mode": "object_detection",
                    "agent_provider_id": agent_provider_id or None,
                    "images": len(images),
                },
            )
        except Exception:  # noqa: BLE001
            pass

        result = run_object_detection(
            entry,
            images=images,
            on_progress=lambda line: self._progress_to_status(line, tag),
        )
        preview = None
        try:
            from orchestration.detection_preview import persist_detection_run_artifacts

            artifacts = persist_detection_run_artifacts(
                self.tool_root,
                run_id,
                answer=result,
                images=images,
            )
            if artifacts:
                preview = artifacts.get("detectionPreview")
        except Exception:  # noqa: BLE001
            pass
        try:
            import json

            from orchestration.run_trace import append_run_event

            parsed = json.loads(result)
            model = parsed.get("model") if isinstance(parsed, dict) else {}
            append_run_event(
                self.tool_root,
                run_id,
                "agent_end",
                actor="engine",
                message=agent_provider_id or "object_detection",
                detail={
                    "mode": "object_detection",
                    "images": len(images),
                    "detection_count": (model or {}).get("detection_count"),
                    "inference_ms": (model or {}).get("inference_ms"),
                    "weights_resident": (model or {}).get("weights_resident"),
                    "execution_provider": (model or {}).get("execution_provider"),
                    "input_width": (model or {}).get("input_width"),
                    "input_height": (model or {}).get("input_height"),
                    "detection_preview": bool(preview),
                    "answer_excerpt": str(result or "")[:2000],
                },
            )
        except Exception:  # noqa: BLE001
            pass
        return result

    def _execute_video_generation(
        self,
        message: dict[str, Any],
        kind: str,
        text: str,
        tag: dict[str, Any],
        run_id: str,
        entry: dict[str, Any],
        cancel_event: threading.Event | None = None,
    ) -> str:
        """ComfyUI clip generation — never advertise the GPU host URL."""
        import json

        from orchestration.structured_logging import emit_log
        from orchestration.video_generation_runtime import (
            VideoGenerationError,
            run_video_generation,
        )

        del message, kind
        agent_provider_id = str(entry.get("id") or "").strip()
        emit_log(
            f"engine video_generation start provider={agent_provider_id}",
            run_id=run_id,
            component="engine",
            extra={"question_id": tag["question_id"]} if tag.get("question_id") else None,
        )
        try:
            result = run_video_generation(
                entry,
                text=text,
                tool_root=self.tool_root,
                identity=self.identity,
                user_id=self.identity.user_id if self.identity else None,
                on_progress=lambda line: self._progress_to_status(line, tag),
                cancel_event=cancel_event,
            )
        except VideoGenerationError as exc:
            raise ValueError(str(exc)) from exc
        return json.dumps(result, ensure_ascii=False, sort_keys=True)

    def _execute_managed_speech(
        self,
        message: dict[str, Any],
        kind: str,
        text: str,
        tag: dict[str, Any],
        run_id: str,
        entry: dict[str, Any],
        *,
        mode: str,
    ) -> str:
        """TTS/STT via managed providers — clients do not call sidecar ports."""
        import json

        from orchestration.structured_logging import emit_log

        del message, kind
        agent_provider_id = str(entry.get("id") or "").strip()
        emit_log(
            f"engine {mode} start provider={agent_provider_id}",
            run_id=run_id,
            component="engine",
            extra={"question_id": tag["question_id"]} if tag.get("question_id") else None,
        )
        if mode == "tts":
            from orchestration.tts_runtime import TtsError, run_tts

            try:
                result = run_tts(
                    entry,
                    text=text,
                    tool_root=self.tool_root,
                    identity=self.identity,
                    user_id=self.identity.user_id if self.identity else None,
                )
            except TtsError as exc:
                raise ValueError(str(exc)) from exc
        else:
            from orchestration.stt_runtime import SttError, run_stt

            try:
                result = run_stt(
                    entry,
                    text=text,
                    tool_root=self.tool_root,
                    identity=self.identity,
                    user_id=self.identity.user_id if self.identity else None,
                )
            except SttError as exc:
                raise ValueError(str(exc)) from exc
        return json.dumps(result, ensure_ascii=False, sort_keys=True)

    def _execute_multimodal(
        self,
        message: dict[str, Any],
        kind: str,
        text: str,
        tag: dict[str, Any],
        run_id: str,
        images: list[Any],
    ) -> str:
        """Vision turn: one VLM completion, no planner and no tools.

        The consumers that send images (HA camera stills) require plain text and
        forbid tool/MCP JSON, and the crew path cannot pass pixels to a model.
        """
        from orchestration.reach_multimodal import run_reach_multimodal
        from orchestration.structured_logging import emit_log

        agent_provider_id = str(
            message.get("agent_provider_id") or message.get("agentProviderId") or ""
        ).strip()
        selected = message.get("selectedAgentProviderIds")
        if selected is None:
            selected = message.get("selected_agent_provider_ids")
        selected_ids: list[str] = []
        if isinstance(selected, list):
            selected_ids = [str(x).strip() for x in selected if str(x or "").strip()]
        if not agent_provider_id and selected_ids:
            agent_provider_id = selected_ids[0]
        if agent_provider_id and agent_provider_id not in selected_ids:
            selected_ids = [agent_provider_id, *selected_ids]

        allowed_ids: list[str] | None = None
        try:
            from orchestration.session_overlay import get_current_overlay

            overlay = get_current_overlay()
            if overlay is not None and overlay.allowed_agent_provider_ids:
                allowed_ids = list(overlay.allowed_agent_provider_ids)
        except Exception:  # noqa: BLE001
            allowed_ids = None

        emit_log(
            f"engine {kind} multimodal start images={len(images)}",
            run_id=run_id,
            component="engine",
            extra={"question_id": tag["question_id"]} if tag.get("question_id") else None,
        )
        try:
            from orchestration.run_trace import append_run_event

            append_run_event(
                self.tool_root,
                run_id,
                "agent_start",
                actor="engine",
                message=agent_provider_id or "vision",
                detail={
                    "mode": "multimodal",
                    "agent_provider_id": agent_provider_id or None,
                    "selected_agent_provider_ids": selected_ids or None,
                    "images": len(images),
                },
            )
        except Exception:  # noqa: BLE001
            pass

        return run_reach_multimodal(
            text=text,
            images=images,
            agent_provider_id=agent_provider_id,
            agent_provider_ids=selected_ids or None,
            allowed_agent_provider_ids=allowed_ids,
            tool_root=self.tool_root,
            on_progress=lambda line: self._progress_to_status(line, tag),
        )

    def _execute_text(
        self,
        message: dict[str, Any],
        kind: str,
        text: str,
        tag: dict[str, Any],
        user_id: str | None,
        session_slug: str,
        run_id: str,
        cancel_event: threading.Event | None = None,
    ) -> str:
        if kind == "direct_agent":
            from orchestration.direct_agent import run_direct_agent
            from orchestration.structured_logging import emit_log

            agent_provider_id = str(
                message.get("agent_provider_id") or message.get("agentProviderId") or ""
            ).strip()
            if not agent_provider_id:
                raise ValueError("direct_agent requires agent_provider_id")

            emit_log(
                "direct_agent start",
                run_id=run_id,
                component="engine",
                extra={"question_id": tag["question_id"]} if tag.get("question_id") else None,
            )

            def progress(line: str) -> None:
                self._progress_to_status(line, tag)

            response_format = message.get("responseFormat") or message.get("response_format")
            json_schema = message.get("jsonSchema") or message.get("json_schema")
            mcp_ids = _mcp_provider_ids(message)
            try:
                from orchestration.run_trace import append_run_event

                append_run_event(
                    self.tool_root,
                    run_id,
                    "agent_start",
                    actor="engine",
                    message=agent_provider_id,
                    detail={
                        "mode": "direct_agent",
                        "agent_provider_id": agent_provider_id,
                        "mcps": mcp_ids,
                    },
                )
            except Exception:  # noqa: BLE001
                pass
            try:
                from orchestration.llm_usage import bind_usage_context, reset_usage_context

                agent_usage_tokens = bind_usage_context(agent_provider_id=agent_provider_id)
            except Exception:  # noqa: BLE001
                agent_usage_tokens = []

            from orchestration.agent_providers_catalog import load_agent_providers_catalog_merged
            from orchestration.dynamic_run import catalog_paths
            from orchestration.execution_queue import (
                infer_priority,
                resolve_app_max_priority,
                resolve_default_priority,
                run_with_execution_only_queue,
            )
            from orchestration.hardware_profile import requirements_from_agent_provider

            ws_paths = catalog_paths(self.tool_root)
            try:
                catalog_entries = load_agent_providers_catalog_merged(ws_paths.agent_providers)
            except Exception:  # noqa: BLE001
                catalog_entries = []
            req = requirements_from_agent_provider(agent_provider_id, catalog_entries)
            app_id = self._resolve_app_id(message)
            app_max = self._priority_cap(app_id, resolve_app_max_priority(app_id))
            overlay_default = resolve_default_priority(app_id)
            has_images = bool(message.get("images"))
            numeric_priority, resolved_label = infer_priority(
                explicit=message.get("priority"),
                label=(
                    str(message.get("priorityLabel") or message.get("priority_label") or "").strip()
                    or None
                ),
                kind="direct_agent",
                has_images=has_images,
                overlay_default=overlay_default,
                app_max=app_max,
            )

            def _run_direct() -> str:
                return run_direct_agent(
                    tool_root=self.tool_root,
                    agent_provider_id=agent_provider_id,
                    goal=text,
                    context=str(message.get("context") or ""),
                    session_slug=session_slug or None,
                    user_id=user_id,
                    mcp_provider_ids=mcp_ids,
                    on_progress=progress,
                    response_format=response_format if isinstance(response_format, dict) else None,
                    json_schema=json_schema if isinstance(json_schema, dict) else None,
                    cancel_event=cancel_event,
                    reply_locale=_reply_locale(message),
                )

            try:
                answer = run_with_execution_only_queue(
                    run_id=run_id,
                    requirements=req,
                    priority=numeric_priority,
                    priority_label=resolved_label,
                    client_id=app_id,
                    on_wait=self._make_queue_wait_callback(tag),
                    execute_fn=_run_direct,
                )
            except Exception:
                try:
                    from orchestration.run_trace import append_run_event

                    append_run_event(
                        self.tool_root,
                        run_id,
                        "agent_end",
                        actor="engine",
                        message="failed",
                        detail={"agent_provider_id": agent_provider_id, "ok": False},
                    )
                except Exception:  # noqa: BLE001
                    pass
                raise
            finally:
                try:
                    if agent_usage_tokens:
                        reset_usage_context(agent_usage_tokens)
                except Exception:  # noqa: BLE001
                    pass
            try:
                from orchestration.run_trace import append_run_event

                append_run_event(
                    self.tool_root,
                    run_id,
                    "agent_end",
                    actor="engine",
                    message="ok",
                    detail={"agent_provider_id": agent_provider_id, "ok": True},
                )
            except Exception:  # noqa: BLE001
                pass
            return answer

        from orchestration.app_prefs import effective_run_mode, get_app_prefs
        from orchestration.dynamic_run import run_dynamic_goal

        def progress(line: str) -> None:
            self._progress_to_status(line, tag)

        app_id = self._resolve_app_id(message)
        prefs = get_app_prefs(self.tool_root, app_id)
        run_mode = effective_run_mode(
            message.get("runMode") or message.get("run_mode"),
            prefs,
            fallback="dynamic",
        )
        if run_mode == "dynamic-iterative":
            # In-process engine path is single-shot; HTTP / CLI still honor iterative.
            progress("runMode=dynamic-iterative requested; engine chat uses single-shot dynamic")
        else:
            progress(f"runMode={run_mode}")

        selected = message.get("selectedAgentProviderIds")
        if selected is None:
            selected = message.get("selected_agent_provider_ids")
        priority = message.get("priority")
        priority_label = (
            str(message.get("priorityLabel") or message.get("priority_label") or "").strip()
            or None
        )
        cap = self._priority_cap(app_id, None)
        if cap is not None and (priority is not None or priority_label is not None):
            # The run path applies the overlay's cap; with no overlay nothing would,
            # so clamp an explicit client request to the operator ceiling here.
            from orchestration.execution_queue import LABEL_FOR_PRIORITY, normalize_priority

            priority, _label = normalize_priority(priority, app_max=cap, label=priority_label)
            priority_label = LABEL_FOR_PRIORITY.get(priority)
        kwargs: dict[str, Any] = {}
        if cancel_event is not None and _accepts_kwarg(run_dynamic_goal, "cancel_event"):
            # Cooperative cancellation: without it the worker thread keeps planning and
            # calling models after the client was told "Cancelled.".
            kwargs["cancel_event"] = cancel_event
        return run_dynamic_goal(
            tool_root=self.tool_root,
            goal=text,
            session_slug=session_slug or None,
            user_id=user_id,
            agent_provider_ids=[str(x) for x in selected] if isinstance(selected, list) else None,
            on_progress=progress,
            run_id=run_id,
            priority=priority,
            priority_label=priority_label,
            on_queue_wait=self._make_queue_wait_callback(tag),
            app_id=app_id,
            **kwargs,
        )

    def _make_queue_wait_callback(self, tag: dict[str, Any]) -> Callable[[Any], None]:
        from orchestration.run_status import PHASE_QUEUED, default_message_for_phase

        def _cb(snap: Any) -> None:
            msg = default_message_for_phase(
                PHASE_QUEUED,
                queue_position=snap.position,
                queue_length=snap.length,
            )
            extra = {
                "queuePhase": snap.phase,
                "queuePosition": snap.position,
                "queueLength": snap.length,
                "queuePriority": snap.priority,
                "queuePriorityLabel": snap.priority_label,
                "elapsedMs": snap.elapsed_ms,
            }
            if snap.quota_reason:
                extra["quotaReason"] = snap.quota_reason
            self._emit_status_extra(
                phase=PHASE_QUEUED,
                processing=True,
                tag=tag,
                message=msg,
                extra=extra,
            )

        return _cb
