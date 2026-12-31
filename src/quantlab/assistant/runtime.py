"""Agent Runtime Adapters (Phase 8.3).

Unified interface for local agent runtimes:
    discover(), health(), capabilities(), create_session(), send_message(),
    stream_events(), resume_session(), cancel(), get_status(), close_session()

Adapters:
* ``claude_code`` — real Claude Code CLI in restricted, tool-free structured
  tool-request mode (``-p --restricted --tools "" --output-format stream-json``).
  Verified flags only; NEVER uses --dangerously-skip-permissions.
* ``codex_cli`` — real Codex CLI ``exec --json --sandbox read-only`` in an
  isolated working directory; structured tool-request mode.
* ``mock`` — deterministic synthetic adapter for DEMO and tests ONLY; clearly
  labelled and never used as a silent fallback for a real runtime.
* ``opencode`` — reserved adapter, reported UNAVAILABLE (not installed).

No silent fallback: unavailable runtimes report explicit UNAVAILABLE + reason.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from quantlab.assistant.security import scrub_secrets

CST = dt.timezone(dt.timedelta(hours=8))


def now_iso() -> str:
    return dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z")


@dataclass
class RuntimeEvent:
    type: str  # text_delta | text_final | session_started | usage | warning | error | done
    text: str = ""
    session_id: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class TurnRequest:
    prompt: str
    system_prompt: str | None = None
    runtime_session_id: str | None = None
    model: str | None = None
    timeout_s: float = 180.0
    cwd: str | None = None
    cancel_event: threading.Event | None = None
    run_id: str | None = None


@dataclass
class TurnResult:
    runtime_id: str
    runtime_session_id: str | None
    text: str
    error: str | None = None
    error_code: str | None = None
    cancelled: bool = False
    timed_out: bool = False
    exit_code: int | None = None
    usage: dict[str, Any] = field(default_factory=dict)
    duration_ms: int = 0
    first_event_ms: int | None = None
    first_token_ms: int | None = None
    resumed: bool = False
    stderr_tail: str | None = None


class ProcessRegistry:
    """Tracks active child processes (process groups) for cancellation and reaping."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._procs: dict[str, dict[str, Any]] = {}

    def register(self, run_id: str, proc: subprocess.Popen[Any], runtime_id: str, session_id: str | None = None) -> None:
        with self._lock:
            self._procs[run_id] = {"proc": proc, "runtime_id": runtime_id, "session_id": session_id, "started": time.time()}

    def unregister(self, run_id: str) -> None:
        with self._lock:
            self._procs.pop(run_id, None)

    def active_count(self) -> int:
        with self._lock:
            return sum(1 for v in self._procs.values() if v["proc"].poll() is None)

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            out = []
            for k, v in self._procs.items():
                p: subprocess.Popen[Any] = v["proc"]
                out.append({"run_id": k, "runtime_id": v["runtime_id"], "pid": p.pid, "poll": p.poll(), "elapsed_s": round(time.time() - v["started"], 2)})
            return out

    def kill_group(self, run_id: str, *, grace_s: float = 3.0) -> bool:
        with self._lock:
            entry = self._procs.get(run_id)
        if not entry:
            return False
        proc: subprocess.Popen[Any] = entry["proc"]
        return _kill_process_group(proc, grace_s=grace_s)

    def kill_session(self, session_id: str) -> int:
        with self._lock:
            ids = [k for k, v in self._procs.items() if v.get("session_id") == session_id]
        n = 0
        for _rid in ids:
            if self.kill_group(_rid):
                n += 1
        return n

    def kill_all(self) -> int:
        with self._lock:
            ids = list(self._procs.keys())
        return sum(1 for rid in ids if self.kill_group(rid, grace_s=1.0))


def _kill_process_group(proc: subprocess.Popen[Any], *, grace_s: float = 3.0) -> bool:
    if proc.poll() is not None:
        return False
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except Exception:  # noqa: BLE001
        try:
            proc.terminate()
        except Exception:  # noqa: BLE001
            return False
    deadline = time.time() + grace_s
    while time.time() < deadline:
        if proc.poll() is not None:
            return True
        time.sleep(0.05)
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:  # noqa: BLE001
        with __import__("contextlib").suppress(Exception):
            proc.kill()
    with __import__("contextlib").suppress(Exception):
        proc.wait(timeout=2.0)
    return True


def _find_binary(env_key: str, names: list[str], extra: list[str] | None = None) -> str | None:
    env = os.environ.get(env_key)
    if env and Path(env).expanduser().exists():
        return str(Path(env).expanduser())
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    for p in extra or []:
        cand = Path(p).expanduser()
        if cand.exists():
            return str(cand)
    return None


def _version(binary: str, args: list[str] | None = None) -> tuple[str | None, str | None]:
    try:
        r = subprocess.run([binary, *(args or ["--version"])], capture_output=True, text=True, timeout=8.0)
        text = (r.stdout or r.stderr or "").strip().splitlines()
        if r.returncode == 0 and text:
            return scrub_secrets(text[0])[:120], None
        return None, scrub_secrets(r.stderr or r.stdout or f"exit {r.returncode}")[:200]
    except Exception as exc:  # noqa: BLE001
        return None, f"{type(exc).__name__}: {exc}"


class BaseAdapter:
    runtime_id = "base"
    label = "Base"

    def __init__(self, registry: ProcessRegistry, sandbox_root: Path):
        self.registry = registry
        self.sandbox_root = Path(sandbox_root)
        self.sandbox_root.mkdir(parents=True, exist_ok=True)

    # --- unified interface
    def discover(self) -> dict[str, Any]:
        raise NotImplementedError

    def health(self) -> dict[str, Any]:
        info = self.discover()
        return {
            "runtime_id": self.runtime_id,
            "available": info["available"],
            "status": "AVAILABLE" if info["available"] else "UNAVAILABLE",
            "version": info.get("version"),
            "binary": info.get("binary"),
            "reason": info.get("reason"),
            "checked_at": now_iso(),
        }

    def capabilities(self) -> dict[str, Any]:
        raise NotImplementedError

    def create_session(self, session_id: str | None = None) -> str:
        return session_id or str(uuid.uuid4())

    def send_message(self, req: TurnRequest, on_event: Callable[[RuntimeEvent], None] | None = None) -> TurnResult:
        raise NotImplementedError

    def stream_events(self, req: TurnRequest, on_event: Callable[[RuntimeEvent], None] | None = None) -> Iterator[RuntimeEvent]:
        events: queue.Queue[RuntimeEvent | None] = queue.Queue()

        def cb(ev: RuntimeEvent) -> None:
            events.put(ev)
            if on_event is not None:
                on_event(ev)

        def worker() -> None:
            try:
                res = self.send_message(req, cb)
                if res.error:
                    events.put(RuntimeEvent("error", text=res.error, session_id=res.runtime_session_id, meta={"code": res.error_code}))
                events.put(RuntimeEvent("done", meta={"result": res}))
            finally:
                events.put(None)

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        while True:
            item = events.get()
            if item is None:
                break
            if item.type == "done":
                break
            yield item

    def resume_session(self, req: TurnRequest, on_event: Callable[[RuntimeEvent], None] | None = None) -> TurnResult:
        if not req.runtime_session_id:
            raise ValueError("resume_session requires runtime_session_id")
        return self.send_message(req, on_event)

    def cancel(self, run_id: str) -> bool:
        return self.registry.kill_group(run_id)

    def cancel_session(self, session_id: str) -> int:
        return self.registry.kill_session(session_id)

    def get_status(self) -> dict[str, Any]:
        return {"runtime_id": self.runtime_id, "active_processes": self.registry.active_count()}

    def close_session(self, runtime_session_id: str | None) -> dict[str, Any]:
        # one-process-per-turn model: no persistent process to close; kill any stray group for the id
        return {"runtime_id": self.runtime_id, "closed": True, "runtime_session_id": runtime_session_id}


class ClaudeCodeAdapter(BaseAdapter):
    runtime_id = "claude_code"
    label = "Claude Code"

    def __init__(self, registry: ProcessRegistry, sandbox_root: Path):
        super().__init__(registry, sandbox_root)
        self.binary = _find_binary(
            "QUANTLAB_CLAUDE_BIN",
            ["claude"],
            ["~/.local/bin/claude", "/opt/homebrew/bin/claude", "/usr/local/bin/claude"],
        )
        self._version_cache: tuple[float, str | None, str | None] | None = None

    def discover(self) -> dict[str, Any]:
        if not self.binary:
            return {"runtime_id": self.runtime_id, "available": False, "version": None, "binary": None, "reason": "claude CLI not found on PATH", "models": []}
        now = time.time()
        if self._version_cache is None or now - self._version_cache[0] > 30:
            ver, err = _version(self.binary)
            self._version_cache = (now, ver, err)
        _, ver, err = self._version_cache
        return {
            "runtime_id": self.runtime_id,
            "available": ver is not None,
            "version": ver,
            "binary": self.binary,
            "reason": None if ver is not None else f"claude --version failed: {err}",
            "models": ["default", "haiku"],
            "mode": "structured_tool_request",
        }

    def capabilities(self) -> dict[str, Any]:
        return {
            "runtime_id": self.runtime_id,
            "streaming": True,
            "resume": True,
            "session_id": True,
            "structured_output": "stream-json (--include-partial-messages)",
            "tools": False,
            "tool_isolation": "restricted + --tools '' (verified init.tools == []); model can only emit whitelisted QuantLab tool requests",
            "permissions_bypass": False,
            "model_selection": ["default", "haiku"],
            "cancel": "process group SIGTERM then SIGKILL",
            "verified_cli_version": "2.1.358",
            "notes": "Run in empty sandbox dir with --restricted --tools '' --strict-mcp-config; no shell/file/SQL tools available to model.",
        }

    def create_session(self, session_id: str | None = None) -> str:
        return session_id or str(uuid.uuid4())

    def _build_args(self, req: TurnRequest, session_id: str) -> list[str]:
        args = [
            self.binary or "claude", "-p", "--verbose",
            "--output-format", "stream-json", "--include-partial-messages",
            "--restricted", "--tools", "", "--strict-mcp-config", "--no-chrome",
            "--settings", '{"permissions":{"defaultMode":"manual"}}',
        ]
        if req.runtime_session_id:
            args += ["--resume", req.runtime_session_id]
        else:
            args += ["--session-id", session_id]
            if req.system_prompt:
                args += ["--system-prompt", req.system_prompt]
        if req.model and req.model not in ("default", ""):
            if req.model != "haiku":
                raise ValueError(f"model {req.model!r} is not in the verified allowlist ['default', 'haiku']")
            args += ["--model", req.model]
        return args

    def _sandbox(self, session_id: str) -> Path:
        d = self.sandbox_root / f"claude_{re.sub(r'[^a-zA-Z0-9_-]', '_', session_id)[:64]}"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def send_message(self, req: TurnRequest, on_event: Callable[[RuntimeEvent], None] | None = None) -> TurnResult:
        info = self.discover()
        if not info["available"]:
            return TurnResult(self.runtime_id, req.runtime_session_id, "", error=f"runtime unavailable: {info['reason']}", error_code="RUNTIME_UNAVAILABLE")
        resumed = bool(req.runtime_session_id)
        sid = req.runtime_session_id or self.create_session()
        try:
            args = self._build_args(req, sid)
        except Exception as exc:  # noqa: BLE001
            return TurnResult(self.runtime_id, sid, "", error=str(exc), error_code="INVALID_MODEL")
        cwd = Path(req.cwd) if req.cwd else self._sandbox(sid)
        cwd.mkdir(parents=True, exist_ok=True)
        run_key = req.run_id or f"run_{uuid.uuid4().hex[:12]}"
        started = time.time()
        first_event_ms: int | None = None
        first_token_ms: int | None = None
        result_text = ""
        acc_text = ""
        session_id = sid
        error: str | None = None
        error_code: str | None = None
        usage: dict[str, Any] = {}
        timed_out = False
        cancelled = False
        exit_code: int | None = None
        stderr_lines: list[str] = []
        proc: subprocess.Popen[Any] | None = None
        try:
            proc = subprocess.Popen(
                args,
                cwd=str(cwd),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                start_new_session=True,
                env={**os.environ, "QUANTLAB_WEB_AGENT": "1"},
            )
            self.registry.register(run_key, proc, self.runtime_id, session_id=sid)
            assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
            try:
                proc.stdin.write(req.prompt)
                proc.stdin.close()
            except Exception:  # noqa: BLE001, SIM105
                pass

            out_q: queue.Queue[str | None] = queue.Queue()

            def _read_out() -> None:
                try:
                    for line in proc.stdout:  # type: ignore[union-attr]
                        out_q.put(line)
                finally:
                    out_q.put(None)

            def _read_err() -> None:
                try:
                    for line in proc.stderr:  # type: ignore[union-attr]
                        if len(stderr_lines) < 40:
                            stderr_lines.append(line.rstrip("\n")[:500])
                except Exception:  # noqa: BLE001, SIM105
                    pass

            threading.Thread(target=_read_out, daemon=True).start()
            threading.Thread(target=_read_err, daemon=True).start()
            deadline = started + max(5.0, float(req.timeout_s))
            stream_done = False
            while not stream_done:
                if req.cancel_event is not None and req.cancel_event.is_set():
                    cancelled = True
                    break
                if time.time() > deadline:
                    timed_out = True
                    break
                try:
                    line = out_q.get(timeout=0.1)
                except queue.Empty:
                    if proc.poll() is not None:
                        try:
                            line = out_q.get(timeout=0.2)
                        except queue.Empty:
                            break
                    else:
                        continue
                if line is None:
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:  # noqa: BLE001
                    continue
                etype = obj.get("type")
                if first_event_ms is None:
                    first_event_ms = int((time.time() - started) * 1000)
                if etype == "system":
                    if obj.get("subtype") == "init":
                        session_id = str(obj.get("session_id") or session_id)
                        if on_event:
                            on_event(RuntimeEvent("session_started", session_id=session_id, meta={"model": obj.get("model"), "tools": obj.get("tools") or [], "cwd_restricted": True}))
                    continue
                if etype == "stream_event":
                    ev = obj.get("event") or {}
                    if ev.get("type") == "content_block_delta":
                        delta = ev.get("delta") or {}
                        if delta.get("type") == "text_delta":
                            text = str(delta.get("text") or "")
                            if text:
                                if first_token_ms is None:
                                    first_token_ms = int((time.time() - started) * 1000)
                                acc_text += text
                                if on_event:
                                    on_event(RuntimeEvent("text_delta", text=text, session_id=session_id))
                    continue
                if etype == "result":
                    result_text = str(obj.get("result") or "")
                    session_id = str(obj.get("session_id") or session_id)
                    usage_raw = obj.get("usage") or {}
                    usage = {
                        "input_tokens": int(usage_raw.get("input_tokens") or 0),
                        "output_tokens": int(usage_raw.get("output_tokens") or 0),
                        "cache_read_input_tokens": int(usage_raw.get("cache_read_input_tokens") or 0),
                        "total_cost_usd": obj.get("total_cost_usd"),
                        "duration_ms": obj.get("duration_ms"),
                        "num_turns": obj.get("num_turns"),
                        "model": (obj.get("modelUsage") or {}) and next(iter(obj.get("modelUsage") or {}), None),
                    }
                    if obj.get("is_error"):
                        error = scrub_secrets(str(obj.get("result") or "agent reported error"))[:500]
                        error_code = "AGENT_ERROR"
                    stream_done = True
                    continue
                if etype == "error":
                    error = scrub_secrets(str(obj.get("message") or obj.get("error") or "runtime error"))[:500]
                    error_code = "AGENT_ERROR"
            if cancelled or timed_out:
                _kill_process_group(proc)
            try:
                exit_code = proc.wait(timeout=5.0)
            except Exception:  # noqa: BLE001
                _kill_process_group(proc)
                exit_code = proc.poll()
        except Exception as exc:  # noqa: BLE001
            error = error or f"{type(exc).__name__}: {exc}"
            error_code = error_code or "RUNTIME_EXECUTION_ERROR"
        finally:
            if proc is not None:
                self.registry.unregister(run_key)
        final_text = result_text if result_text else acc_text
        if not final_text and not error:
            if cancelled:
                error_code = "CANCELLED"
            elif timed_out:
                error = f"agent runtime timed out after {req.timeout_s}s"
                error_code = "TIMEOUT"
            else:
                tail = scrub_secrets(" | ".join(stderr_lines[-3:]))[:300]
                error = f"agent runtime exited without result (exit {exit_code}){': ' + tail if tail else ''}"
                error_code = "EMPTY_RESULT"
        duration_ms = int((time.time() - started) * 1000)
        if on_event and final_text and not cancelled and not timed_out:
            on_event(RuntimeEvent("text_final", text=final_text, session_id=session_id, meta={"usage": usage}))
        return TurnResult(
            runtime_id=self.runtime_id, runtime_session_id=session_id, text=final_text,
            error=error, error_code=error_code, cancelled=cancelled, timed_out=timed_out,
            exit_code=exit_code, usage=usage, duration_ms=duration_ms,
            first_event_ms=first_event_ms, first_token_ms=first_token_ms, resumed=resumed,
            stderr_tail=scrub_secrets(" | ".join(stderr_lines[-3:]))[:300] if stderr_lines else None,
        )


class CodexAdapter(BaseAdapter):
    runtime_id = "codex_cli"
    label = "Codex CLI"

    def __init__(self, registry: ProcessRegistry, sandbox_root: Path):
        super().__init__(registry, sandbox_root)
        self.binary = _find_binary(
            "QUANTLAB_CODEX_BIN",
            ["codex"],
            ["~/.local/bin/codex", "/opt/homebrew/bin/codex", "/usr/local/bin/codex"],
        )
        self._version_cache: tuple[float, str | None, str | None] | None = None

    def discover(self) -> dict[str, Any]:
        if not self.binary:
            return {"runtime_id": self.runtime_id, "available": False, "version": None, "binary": None, "reason": "codex CLI not found on PATH", "models": []}
        now = time.time()
        if self._version_cache is None or now - self._version_cache[0] > 30:
            ver, err = _version(self.binary)
            self._version_cache = (now, ver, err)
        _, ver, err = self._version_cache
        return {
            "runtime_id": self.runtime_id,
            "available": ver is not None,
            "version": ver,
            "binary": self.binary,
            "reason": None if ver is not None else f"codex --version failed: {err}",
            "models": ["default"],
            "mode": "structured_tool_request",
        }

    def capabilities(self) -> dict[str, Any]:
        return {
            "runtime_id": self.runtime_id,
            "streaming": True,
            "resume": True,
            "resume_verified": "codex exec resume <thread_id> --json -c sandbox_mode=\"read-only\" (verified CLI 0.180.0)",
            "session_id": True,
            "structured_output": "codex exec --json JSONL events",
            "tools": False,
            "tool_isolation": "OS read-only sandbox in empty isolated cwd (no files to read/write); structured tool-request mode; CLI has no flag to fully disable built-in shell",
            "permissions_bypass": False,
            "model_selection": ["default"],
            "cancel": "process group SIGTERM then SIGKILL",
            "verified_cli_version": "0.180.0",
            "notes": "Verified default model only (some explicit models rejected by account). Read-only sandbox enforced; no approval bypass.",
        }

    def _sandbox(self, session_id: str) -> Path:
        d = self.sandbox_root / f"codex_{re.sub(r'[^a-zA-Z0-9_-]', '_', session_id)[:64]}"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _build_args(self, req: TurnRequest, cwd: Path) -> list[str]:
        if req.model and req.model not in ("default", ""):
            raise ValueError("codex model selection is limited to the verified default model")
        base = [self.binary or "codex", "exec"]
        if req.runtime_session_id:
            # `codex exec resume` does not accept --sandbox/-C; sandbox is enforced via config
            base += ["resume", req.runtime_session_id, "--json", "--skip-git-repo-check", "-c", 'sandbox_mode="read-only"', "-c", 'approval_policy="never"', "-"]
            return base
        base += ["--json", "--sandbox", "read-only", "--skip-git-repo-check", "-C", str(cwd), "--config", 'approval_policy="never"', "-"]
        return base

    def send_message(self, req: TurnRequest, on_event: Callable[[RuntimeEvent], None] | None = None) -> TurnResult:
        info = self.discover()
        if not info["available"]:
            return TurnResult(self.runtime_id, req.runtime_session_id, "", error=f"runtime unavailable: {info['reason']}", error_code="RUNTIME_UNAVAILABLE")
        resumed = bool(req.runtime_session_id)
        session_id = req.runtime_session_id
        cwd = Path(req.cwd) if req.cwd else self._sandbox(session_id or uuid.uuid4().hex[:8])
        cwd.mkdir(parents=True, exist_ok=True)
        try:
            args = self._build_args(req, cwd)
        except Exception as exc:  # noqa: BLE001
            return TurnResult(self.runtime_id, session_id, "", error=str(exc), error_code="INVALID_MODEL")
        prompt = req.prompt if not req.system_prompt else f"{req.system_prompt}\n\n---\n\n{req.prompt}"
        run_key = req.run_id or f"run_{uuid.uuid4().hex[:12]}"
        started = time.time()
        first_event_ms: int | None = None
        first_token_ms: int | None = None
        acc_text = ""
        error: str | None = None
        error_code: str | None = None
        usage: dict[str, Any] = {}
        timed_out = False
        cancelled = False
        exit_code: int | None = None
        stderr_lines: list[str] = []
        proc: subprocess.Popen[Any] | None = None
        try:
            proc = subprocess.Popen(
                args, cwd=str(cwd), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, bufsize=1, start_new_session=True, env={**os.environ, "QUANTLAB_WEB_AGENT": "1"},
            )
            self.registry.register(run_key, proc, self.runtime_id, session_id=session_id)
            assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
            try:
                proc.stdin.write(prompt)
                proc.stdin.close()
            except Exception:  # noqa: BLE001, SIM105
                pass
            out_q: queue.Queue[str | None] = queue.Queue()

            def _read_out() -> None:
                try:
                    for line in proc.stdout:  # type: ignore[union-attr]
                        out_q.put(line)
                finally:
                    out_q.put(None)

            def _read_err() -> None:
                try:
                    for line in proc.stderr:  # type: ignore[union-attr]
                        if len(stderr_lines) < 40:
                            stderr_lines.append(line.rstrip("\n")[:500])
                except Exception:  # noqa: BLE001, SIM105
                    pass

            threading.Thread(target=_read_out, daemon=True).start()
            threading.Thread(target=_read_err, daemon=True).start()
            deadline = started + max(5.0, float(req.timeout_s))
            stream_done = False
            while not stream_done:
                if req.cancel_event is not None and req.cancel_event.is_set():
                    cancelled = True
                    break
                if time.time() > deadline:
                    timed_out = True
                    break
                try:
                    line = out_q.get(timeout=0.1)
                except queue.Empty:
                    if proc.poll() is not None:
                        try:
                            line = out_q.get(timeout=0.2)
                        except queue.Empty:
                            break
                    else:
                        continue
                if line is None:
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:  # noqa: BLE001
                    continue
                if first_event_ms is None:
                    first_event_ms = int((time.time() - started) * 1000)
                etype = obj.get("type")
                if etype == "thread.started":
                    session_id = str(obj.get("thread_id") or session_id)
                    if on_event:
                        on_event(RuntimeEvent("session_started", session_id=session_id, meta={"sandbox": "read-only"}))
                elif etype == "item.completed":
                    item = obj.get("item") or {}
                    if item.get("type") == "agent_message":
                        text = str(item.get("text") or "")
                        if text:
                            if first_token_ms is None:
                                first_token_ms = int((time.time() - started) * 1000)
                            acc_text += text
                            if on_event:
                                on_event(RuntimeEvent("text_delta", text=text, session_id=session_id))
                elif etype == "turn.completed":
                    u = obj.get("usage") or {}
                    usage = {
                        "input_tokens": int(u.get("input_tokens") or 0),
                        "output_tokens": int(u.get("output_tokens") or 0),
                        "cached_input_tokens": int(u.get("cached_input_tokens") or 0),
                    }
                    stream_done = True
                elif etype in ("error", "turn.failed"):
                    err_obj = obj.get("error") or {}
                    msg = err_obj.get("message") if isinstance(err_obj, dict) else str(err_obj)
                    error = scrub_secrets(str(msg or obj.get("message") or "codex error"))[:500]
                    error_code = "AGENT_ERROR"
                    if etype == "turn.failed":
                        stream_done = True
            if cancelled or timed_out:
                _kill_process_group(proc)
            try:
                exit_code = proc.wait(timeout=5.0)
            except Exception:  # noqa: BLE001
                _kill_process_group(proc)
                exit_code = proc.poll()
        except Exception as exc:  # noqa: BLE001
            error = error or f"{type(exc).__name__}: {exc}"
            error_code = error_code or "RUNTIME_EXECUTION_ERROR"
        finally:
            if proc is not None:
                self.registry.unregister(run_key)
        final_text = acc_text
        if not final_text and not error:
            if cancelled:
                error_code = "CANCELLED"
            elif timed_out:
                error = f"agent runtime timed out after {req.timeout_s}s"
                error_code = "TIMEOUT"
            else:
                tail = scrub_secrets(" | ".join(stderr_lines[-3:]))[:300]
                error = f"codex runtime exited without result (exit {exit_code}){': ' + tail if tail else ''}"
                error_code = "EMPTY_RESULT"
        duration_ms = int((time.time() - started) * 1000)
        if on_event and final_text and not cancelled and not timed_out:
            on_event(RuntimeEvent("text_final", text=final_text, session_id=session_id, meta={"usage": usage}))
        return TurnResult(
            runtime_id=self.runtime_id, runtime_session_id=session_id, text=final_text,
            error=error, error_code=error_code, cancelled=cancelled, timed_out=timed_out,
            exit_code=exit_code, usage=usage, duration_ms=duration_ms,
            first_event_ms=first_event_ms, first_token_ms=first_token_ms, resumed=resumed,
            stderr_tail=scrub_secrets(" | ".join(stderr_lines[-3:]))[:300] if stderr_lines else None,
        )


class OpenCodeAdapter(BaseAdapter):
    runtime_id = "opencode"
    label = "OpenCode (reserved)"

    def discover(self) -> dict[str, Any]:
        return {"runtime_id": self.runtime_id, "available": False, "version": None, "binary": None, "reason": "opencode not installed; reserved adapter (Phase 8.3 audit)", "models": []}

    def capabilities(self) -> dict[str, Any]:
        return {"runtime_id": self.runtime_id, "streaming": False, "resume": False, "tools": False, "reserved": True}

    def send_message(self, req: TurnRequest, on_event: Callable[[RuntimeEvent], None] | None = None) -> TurnResult:
        return TurnResult(self.runtime_id, req.runtime_session_id, "", error="runtime unavailable: opencode not installed", error_code="RUNTIME_UNAVAILABLE")


class MockAdapter(BaseAdapter):
    """Deterministic synthetic adapter for DEMO and automated tests ONLY."""

    runtime_id = "mock"
    label = "Mock (DEMO/tests only)"

    def __init__(self, registry: ProcessRegistry, sandbox_root: Path):
        super().__init__(registry, sandbox_root)
        self._lang_by_session: dict[str, bool] = {}

    def discover(self) -> dict[str, Any]:
        return {
            "runtime_id": self.runtime_id, "available": True, "version": "mock-1.0",
            "binary": None, "reason": None, "models": ["mock"], "mode": "synthetic_demo_only",
            "synthetic_demo_only": True,
        }

    def capabilities(self) -> dict[str, Any]:
        return {
            "runtime_id": self.runtime_id, "streaming": True, "resume": True, "session_id": True,
            "tools": False, "synthetic_demo_only": True,
            "notes": "No LLM. Deterministic scripted responses for DEMO/tests only; never used as fallback for a real runtime.",
        }

    def send_message(self, req: TurnRequest, on_event: Callable[[RuntimeEvent], None] | None = None) -> TurnResult:
        started = time.time()
        sid = req.runtime_session_id or self.create_session()
        if on_event:
            on_event(RuntimeEvent("session_started", session_id=sid, meta={"synthetic_demo_only": True}))
        text_in = req.prompt
        has_tool_result = "TOOL_RESULT" in text_in and "{" in text_in
        first_token_ms: int | None = None

        delay_s = float(os.environ.get("QUANTLAB_MOCK_STREAM_DELAY_S", "0") or 0) or 0.005

        def emit_chunk(s: str) -> None:
            nonlocal first_token_ms
            if first_token_ms is None:
                first_token_ms = int((time.time() - started) * 1000)
            if on_event:
                on_event(RuntimeEvent("text_delta", text=s, session_id=sid))
            time.sleep(delay_s)

        if req.cancel_event is not None and req.cancel_event.is_set():
            return TurnResult(self.runtime_id, sid, "", error="cancelled", error_code="CANCELLED", cancelled=True, duration_ms=int((time.time() - started) * 1000))
        if not has_tool_result:
            user_part = text_in.split("ATTACHED PAGE CONTEXT")[0]
            if "USER MESSAGE:" in user_part:
                user_part = user_part.split("USER MESSAGE:", 1)[1]
            user_part = user_part.split("AVAILABLE TOOLS")[0]
            latin = sum(1 for c in user_part if c.isascii() and c.isalpha())
            cjk = sum(1 for c in user_part if "\u4e00" <= c <= "\u9fff")
            en = latin > max(12, cjk * 2)
            self._lang_by_session[sid] = en
            low_part = user_part.lower()
            tool = None
            args: dict[str, Any] = {}
            if any(k in user_part for k in ("回测", "backtest")) or ("backtest" in low_part):
                tool, args = "submit_backtest_job", {"topic": user_part.strip()[:200], "top_n": 30}
            elif any(k in user_part for k in ("亏", "盈亏", "PnL", "pnl", "收益", "账户")) or any(k in low_part for k in ("lose", "loss", "pnl", "portfolio", "account", "every strategy", "trading cost")):
                tool, args = "get_account_summary", {"include_fees": True}
            elif any(k in user_part for k in ("预测", "前向")) or "forward" in low_part:
                tool, args = "get_forward_summary", {}
            elif any(k in user_part for k in ("因子",)) or "factor" in low_part:
                tool, args = "list_factors", {"limit": 10}
            elif any(k in user_part for k in ("论文",)) or "paper" in low_part:
                tool, args = "search_papers", {"limit": 5}
            elif any(k in user_part for k in ("研究任务", "任务")) or " job" in low_part or low_part.strip().startswith("job"):
                tool, args = "get_job_status", {}
            elif any(k in user_part for k in ("数据质量", "数据", "缺口")) or any(k in low_part for k in ("data quality", "data gap", "coverage")):
                tool, args = "get_data_quality", {}
            if tool is not None:
                lead = "Querying local QuantLab tools (synthetic DEMO mock)…\n\n" if en else "正在通过 QuantLab 本地工具查询真实数据…\n\n"
                emit_chunk(lead)
                payload = json.dumps({"quantlab_tool_request": {"tool": tool, "arguments": args}}, ensure_ascii=False)
                emit_chunk(payload)
                txt = lead + payload
                if on_event:
                    on_event(RuntimeEvent("text_final", text=txt, session_id=sid))
                return TurnResult(self.runtime_id, sid, txt, usage={"input_tokens": 0, "output_tokens": 0, "synthetic_demo_only": True}, duration_ms=int((time.time() - started) * 1000), first_event_ms=first_token_ms, first_token_ms=first_token_ms, resumed=bool(req.runtime_session_id))
            reply = ("(Mock runtime / synthetic DEMO) I received your question. Switch to Claude Code or Codex for real analysis; Mock is DEMO/tests only and does not call any real model."
                     if en else "（Mock 运行时 / 合成演示）我收到了你的问题。真实分析请切换到 Claude Code 或 Codex 运行时；Mock 仅用于 DEMO 与测试，不调用任何真实模型。")
            emit_chunk(reply)
            if on_event:
                on_event(RuntimeEvent("text_final", text=reply, session_id=sid))
            return TurnResult(self.runtime_id, sid, reply, usage={"synthetic_demo_only": True}, duration_ms=int((time.time() - started) * 1000), first_event_ms=first_token_ms, first_token_ms=first_token_ms, resumed=bool(req.runtime_session_id))
        # Parse tool result block from prompt (first JSON object after TOOL_RESULT).
        tool_name = "tool"
        summary = "工具返回结果"
        data_preview = ""
        table_rows: list[tuple[str, str]] = []
        idx = text_in.find("TOOL_RESULT")
        if idx >= 0:
            brace = text_in.find("{", idx)
            if brace >= 0:
                try:
                    obj, _ = json.JSONDecoder().raw_decode(text_in[brace:])
                    tool_name = str(obj.get("tool") or tool_name)
                    summary = str(obj.get("summary") or summary)
                    data = obj.get("data")
                    data_preview = json.dumps(data, ensure_ascii=False)[:1200] if data is not None else ""
                    if isinstance(data, dict):
                        for section in ("totals", "fee_summary", "reconciliation"):
                            sec = data.get(section)
                            if isinstance(sec, dict):
                                for k, v in sec.items():
                                    if len(table_rows) >= 10:
                                        break
                                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                                        table_rows.append((f"{section}.{k}", f"{v:,.2f}" if isinstance(v, float) else str(v)))
                except Exception:  # noqa: BLE001
                    summary = "工具结果解析失败"
        en = bool(self._lang_by_session.get(sid, False))
        if en:
            head = f"**Mock runtime / synthetic DEMO — called local tool `{tool_name}`**\n\n- Summary: {summary}\n- Data mode: {os.environ.get('QUANTLAB_WEB_MODE', 'DEMO')} (Mock is DEMO/tests only)\n\n"
            table = ("| Metric | Value |\n|---|---:|\n" + "\n".join(f"| {k} | {v} |" for k, v in table_rows) + "\n\n") if table_rows else ""
            tail = "\nValues come from the local tool result (synthetic DEMO fixture); use a real Agent runtime for complete analysis."
        else:
            head = f"**（Mock 运行时 / 合成演示）已调用本地工具 `{tool_name}`**\n\n- 摘要：{summary}\n- 数据模式：{os.environ.get('QUANTLAB_WEB_MODE', 'DEMO')}（Mock 运行时仅用于 DEMO/测试）\n\n"
            table = ("| 指标 | 数值 |\n|---|---:|\n" + "\n".join(f"| {k} | {v} |" for k, v in table_rows) + "\n\n") if table_rows else ""
            tail = "\n以上数值来自本地工具返回，未由模型编造；完整分析请使用真实 Agent 运行时。"
        reply = head + table + (f"```json\n{data_preview}\n```\n" if data_preview else "") + tail
        for i in range(0, len(reply), 60):
            if req.cancel_event is not None and req.cancel_event.is_set():
                return TurnResult(self.runtime_id, sid, reply[:i], error="cancelled", error_code="CANCELLED", cancelled=True, duration_ms=int((time.time() - started) * 1000))
            emit_chunk(reply[i : i + 60])
        if on_event:
            on_event(RuntimeEvent("text_final", text=reply, session_id=sid))
        return TurnResult(
            self.runtime_id, sid, reply, usage={"input_tokens": 0, "output_tokens": 0, "synthetic_demo_only": True},
            duration_ms=int((time.time() - started) * 1000), first_event_ms=first_token_ms, first_token_ms=first_token_ms,
            resumed=bool(req.runtime_session_id),
        )


class RuntimeManager:
    """Discovers and owns all adapters. Mock is selected only in DEMO or explicit tests."""

    def __init__(self, sandbox_root: Path):
        self.registry = ProcessRegistry()
        self.sandbox_root = Path(sandbox_root)
        self.adapters: dict[str, BaseAdapter] = {
            "claude_code": ClaudeCodeAdapter(self.registry, self.sandbox_root),
            "codex_cli": CodexAdapter(self.registry, self.sandbox_root),
            "mock": MockAdapter(self.registry, self.sandbox_root),
            "opencode": OpenCodeAdapter(self.registry, self.sandbox_root),
        }

    def get(self, runtime_id: str) -> BaseAdapter:
        if runtime_id not in self.adapters:
            raise KeyError(f"unknown agent runtime {runtime_id!r}")
        return self.adapters[runtime_id]

    def discover(self) -> list[dict[str, Any]]:
        out = []
        for _rid, ad in self.adapters.items():
            info = ad.discover()
            info["capabilities"] = ad.capabilities()
            info["label"] = ad.label
            out.append(info)
        return out

    def health(self) -> dict[str, Any]:
        items = [ad.health() for ad in self.adapters.values()]
        return {
            "checked_at": now_iso(),
            "runtimes": items,
            "available": [i["runtime_id"] for i in items if i["available"]],
            "active_processes": self.registry.active_count(),
            "mock_usage_policy": "mock is available for DEMO/tests only and is never used as a silent fallback",
        }

    def default_runtime(self, mode: str) -> str:
        if mode == "DEMO":
            return "mock"
        for rid in ("claude_code", "codex_cli"):
            if self.adapters[rid].discover().get("available"):
                return rid
        return "claude_code"  # explicit UNAVAILABLE at send time (no silent fallback)

    def cancel_all(self) -> int:
        return self.registry.kill_all()


__all__ = [
    "RuntimeEvent", "TurnRequest", "TurnResult", "ProcessRegistry", "BaseAdapter",
    "ClaudeCodeAdapter", "CodexAdapter", "MockAdapter", "OpenCodeAdapter", "RuntimeManager",
]
