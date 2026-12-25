"""BYOM local CLI handoff. No credentials, authorization, retries or scheduler.

A caller must durably claim the request before run(). A completed text receipt is
transport evidence, not verified truth, tool authority, or OS isolation proof.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import threading
import time
from typing import Mapping

DISABLED = "DISABLED"
VERIFIED_OUTPUT = "VERIFIED_OUTPUT"
HOLD_UNKNOWN_SEND = "HOLD_UNKNOWN_SEND"
HOLD_LOCAL_CONFIG = "HOLD_LOCAL_CONFIG"
ISOLATION_POLICY = "owner-attested-isolated-text"
MAX_PROMPT_BYTES = 64 * 1024
MAX_TEXT_BYTES = 128 * 1024
_MAX_EXECUTABLE_BYTES = 512 * 1024 * 1024
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_REQUEST = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z")
_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./:-]{0,127}\Z")
_PROVIDER = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}\Z")
_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)

# Only operating-system path/locale variables and the official CLI's *home path*.
# No generic environment copy, API keys, cloud/SSH/Git tokens or hooks.
_ENV_KEYS = frozenset({
    "PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "WINDIR", "COMSPEC",
    "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE", "APPDATA",
    "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME",
    "CODEX_HOME", "HERMES_HOME",
})


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _safe_request_id(value: str) -> str:
    if type(value) is not str or not _REQUEST.fullmatch(value):
        raise ValueError("invalid request id")
    return value


def _absolute_path(value: str | Path, *, file: bool) -> Path:
    p = Path(value)
    if not p.is_absolute() or p.resolve(strict=True) != p:
        raise ValueError("path must be canonical and absolute")
    s = p.lstat()
    if p.is_symlink() or getattr(s, "st_file_attributes", 0) & _REPARSE:
        raise ValueError("symlink/reparse path not accepted")
    if not (stat.S_ISREG(s.st_mode) if file else stat.S_ISDIR(s.st_mode)):
        raise ValueError("invalid path type")
    for parent in p.parents:
        a = parent.lstat()
        if parent.is_symlink() or getattr(a, "st_file_attributes", 0) & _REPARSE:
            raise ValueError("symlink/reparse parent not accepted")
    return p


def _executable_pin(path: Path) -> str:
    s = path.lstat()
    if not 0 < s.st_size <= _MAX_EXECUTABLE_BYTES:
        raise ValueError("executable size outside allowed bound")
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    t = path.lstat()
    if (s.st_size, s.st_ino, s.st_ctime_ns, s.st_mtime_ns) != (
        t.st_size, t.st_ino, t.st_ctime_ns, t.st_mtime_ns
    ):
        raise ValueError("executable drift")
    return h.hexdigest()


def _environment(kind: str) -> dict[str, str]:
    # Preserve Windows' original variable capitalization.
    values = {k: v for k, v in os.environ.items() if k.upper() in _ENV_KEYS}
    # Other provider's home is unnecessary. No auth flow or auth-file parsing.
    excluded = "HERMES_HOME" if kind in ("codex","codex_app_server") else "CODEX_HOME"
    return {k: v for k, v in values.items() if k.upper() != excluded}


@dataclass(frozen=True)
class ProviderConfig:
    """Only construct from explicitly reviewed local operator configuration.

    executable_sha256 pins the user-installed launcher (not its entire dependency
    chain). No task data, model output, or incoming messages may configure this.
    The isolation policy is an operator assertion, not platform verification.
    """
    kind: str
    executable: str
    executable_sha256: str
    workspace_root: str
    isolation_policy: str
    enabled: bool = False
    model: str | None = None
    provider: str | None = None
    timeout_seconds: int = 120
    max_output_bytes: int = 512 * 1024
    reserve_percent: int = 10

    @classmethod
    def from_owner_config(cls, values: Mapping[str, object]) -> "ProviderConfig":
        expected = {
            "kind", "executable", "executable_sha256", "workspace_root",
            "isolation_policy", "enabled", "model", "provider",
            "timeout_seconds", "max_output_bytes", "reserve_percent",
        }
        if type(values) is not dict or not set(values) <= expected:
            raise ValueError("unrecognized provider configuration")
        required = {"kind", "executable", "executable_sha256", "workspace_root",
                    "isolation_policy", "enabled"}
        if not required <= set(values):
            raise ValueError("incomplete provider configuration")
        return cls(**values)

    def validated(self) -> tuple[Path, Path]:
        if self.enabled is not True:
            raise ValueError("provider disabled")
        if type(self.kind) is not str or self.kind not in {"codex", "hermes","codex_app_server"}:
            raise ValueError("unsupported CLI provider")
        if self.isolation_policy != ISOLATION_POLICY:
            raise ValueError("explicit isolated text execution policy required")
        if type(self.executable_sha256) is not str or not _SHA.fullmatch(self.executable_sha256):
            raise ValueError("approved executable SHA-256 required")
        if type(self.executable) is not str or type(self.workspace_root) is not str:
            raise ValueError("explicit canonical executable and workspace required")
        if type(self.timeout_seconds) is not int or not 1 <= self.timeout_seconds <= 600:
            raise ValueError("timeout outside allowed bounds")
        if type(self.max_output_bytes) is not int or not 4096 <= self.max_output_bytes <= 2 * 1024 * 1024:
            raise ValueError("output bound outside allowed bounds")
        if type(self.reserve_percent) is not int or not 0 <= self.reserve_percent < 100:
            raise ValueError("reserve percent outside allowed bounds")
        if self.model is not None and (type(self.model) is not str or not _MODEL.fullmatch(self.model)):
            raise ValueError("invalid explicit model")
        if self.kind in ("codex","codex_app_server") and self.provider is not None:
            raise ValueError("Codex provider override not supported")
        if self.kind == "hermes" and (self.model is None or type(self.provider) is not str
                                       or not _PROVIDER.fullmatch(self.provider)
                                       or self.provider.lower() in {"auto", "custom", "ollama"}):
            raise ValueError("Hermes requires explicit official configured model/provider")
        path = _absolute_path(self.executable, file=True)
        root = _absolute_path(self.workspace_root, file=False)
        names = {"codex","codex.exe"} if self.kind=="codex_app_server" else {self.kind, self.kind + ".exe"}
        if os.name != "nt" and self.kind == "codex":
            names.add("codex.js")  # official npm launcher, only as executable shebang file
        if path.name.lower() not in names:
            raise ValueError("unexpected CLI executable name")
        if os.name == "nt" and path.suffix.lower() != ".exe":
            raise ValueError("Windows requires native .exe, not shell wrappers")
        if os.name != "nt" and not os.access(path, os.X_OK):
            raise ValueError("CLI not executable")
        if _executable_pin(path) != self.executable_sha256:
            raise ValueError("executable hash mismatch")
        return path, root


@dataclass(frozen=True)
class ProviderResult:
    state: str
    text: str | None
    receipt: dict


def _receipt(request_id: str, raw: bytes, provider: str, state: str,
             reason: str, *, launched: bool, output: str | None = None,
             stdout: bytes | None = None, elapsed_ms: int = 0,
             exit_code: int | None = None) -> ProviderResult:
    data = {
        "kind": "ELYSION_PROVIDER_TEXT_RECEIPT_V1",
        "request_id": request_id, "provider": provider, "state": state,
        "prompt_sha": _digest(raw), "output_sha": _digest(output.encode("utf-8")) if output is not None else None,
        "stream_sha": _digest(stdout) if stdout is not None else None,
        "reason": reason, "launched": launched, "elapsed_ms": elapsed_ms,
        "exit_code": exit_code,
        "tool_authority": False, "fact_verified": False,
        "isolation_verified": False, "operator_isolation_assertion": launched,
        "automatic_retry": False,
    }
    return ProviderResult(state, output, data)


class DisabledProvider:
    def run(self, prompt: str, *, cwd: Path, request_id: str) -> ProviderResult:
        request_id = _safe_request_id(request_id)
        if type(prompt) is not str:
            raise ValueError("prompt must be text")
        raw = prompt.encode("utf-8")
        if len(raw) > MAX_PROMPT_BYTES:
            return _receipt(request_id, raw, "disabled", HOLD_LOCAL_CONFIG, "PROMPT_BOUND", launched=False)
        return _receipt(request_id, raw, "disabled", DISABLED, "OWNER_PROVIDER_NOT_ENABLED", launched=False)


def _command(config: ProviderConfig, path: Path) -> list[str]:
    # No task-derived arguments. Prompt always on stdin, never argv.
    if config.kind == "codex":
        command = [str(path), "--ask-for-approval", "never",
                   "--disable", "shell_tool", "--disable", "hooks",
                   "--disable", "unbounded_connection_retries",
                   "-c", 'forced_login_method="chatgpt"', "-c", 'model_provider="openai"', "-c", "project_doc_max_bytes=0",
                   "exec", "--sandbox", "read-only", "--ignore-user-config", "--no-subagents",
                   "--ephemeral", "--skip-git-repo-check", "--json",
                   "--color", "never", "-c", 'web_search="disabled"',
                   "-c", "mcp_servers={}"]
        if config.model is not None:
            command += ["--model", config.model]
        return command + ["-"]
    # Hermes interprets --toolsets "" as a request for platform defaults.
    # Safe mode ignores the very profile setting that disables those defaults.
    # The owner-controlled Hermes text profile is checked before launch.
    return [str(path), "chat", "--query-file", "-", "--oneshot",
            "--format", "stream-json", "--ignore-rules", "--source", "tool",
            "--max-turns", "1", "--model", config.model,
            "--provider", config.provider]


def _hermes_text_environment() -> dict[str, str]:
    """Use the existing official dedicated profile; never read auth or .env.
    
    JSON is a subset of YAML, so this non-secret profile can be parsed without
    another dependency. Check only fields controlling this text-only route.
    OS isolation and the provider's account/payment policy remain owner duties.
    """
    env = _environment("hermes")
    key = next((k for k in env if k.upper() == "HERMES_HOME"), None)
    if key is None:
        raise ValueError("explicit dedicated Hermes home required")
    home = _absolute_path(env[key], file=False)
    config_path = _absolute_path(home / "config.yaml", file=True)
    settings = json.loads(config_path.read_text(encoding="utf-8-sig"))
    required = {
        "platform_toolsets": {"cli": []},
        "agent": {"coding_context": "off"},
        "compression": {"enabled": False},
        "memory": {"memory_enabled": False, "user_profile_enabled": False, "nudge_interval": 0},
        "auxiliary": {"free_only": True, "transient_retries": 0},
        "plugins": {"auto_update_check_hours": 0, "auto_apply": False},
    }
    if not isinstance(settings, dict):
        raise ValueError("Hermes profile must be a non-secret JSON object")
    for section, fields in required.items():
        actual = settings.get(section)
        if not isinstance(actual, dict) or any(
            k not in actual or type(actual[k]) is not type(v) or actual[k] != v
            for k, v in fields.items()
        ):
            raise ValueError("Hermes text profile setting refused")
    if (settings.get("fallback_providers") != [] or settings.get("fallback_model") not in (None, [], {})
            or settings.get("mcp_servers", {}) != {} or settings.get("hooks", {}) != {}):
        raise ValueError("Hermes fallback, MCP or hooks refused")
    auxiliary = settings["auxiliary"]
    for name, fields in {
        "title_generation": {"enabled": False, "model_upgrade_enabled": False},
        "background_review": {"enabled": False},
    }.items():
        entry = auxiliary.get(name)
        if not isinstance(entry, dict) or any(entry.get(k) is not v for k, v in fields.items()):
            raise ValueError("Hermes auxiliary inference refused")
    if settings.get("plugins", {}).get("enabled", []) != []:
        raise ValueError("Hermes extension plugin refused")
    return env


@dataclass(frozen=True)
class _Capture:
    launched: bool
    reason: str
    stdout: bytes
    returncode: int | None
    elapsed_ms: int


def _kill(process: subprocess.Popen) -> None:
    # POSIX own process group. On Windows Popen.kill is direct child only;
    # operator isolation/containment must cover any descendants.
    try:
        if os.name != "nt":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
    except (OSError, ProcessLookupError):
        pass


def _run_bounded(command: list[str], raw: bytes, *, cwd: Path, kind: str,
                 timeout: int, max_bytes: int, env: Mapping[str, str] | None = None) -> _Capture:
    start = time.monotonic()
    options = {"start_new_session": True} if os.name != "nt" else {
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)
    }
    try:
        p = subprocess.Popen(command, cwd=str(cwd), stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             shell=False, env=_environment(kind) if env is None else env, **options)
    except (OSError, ValueError):
        return _Capture(False, "EXECUTABLE_START_FAILED", b"", None, int((time.monotonic()-start)*1000))
    assert p.stdin is not None and p.stdout is not None and p.stderr is not None
    stdout = bytearray()
    overflow = threading.Event()
    io_failed = threading.Event()
    # stderr content is never retained; only counts toward the output bound.
    counts = [0, 0]
    def reader(stream, index: int):
        try:
            while True:
                block = stream.read(8192)
                if not block:
                    return
                counts[index] += len(block)
                if counts[index] > max_bytes:
                    overflow.set()
                    return
                if index == 0:
                    stdout.extend(block)
        except (OSError, ValueError):
            io_failed.set()
        finally:
            try:
                stream.close()
            except OSError:
                pass
    def writer():
        try:
            p.stdin.write(raw)
            p.stdin.close()
        except (OSError, ValueError):
            io_failed.set()
    threads = [
        threading.Thread(target=reader, args=(p.stdout, 0), daemon=True),
        threading.Thread(target=reader, args=(p.stderr, 1), daemon=True),
        threading.Thread(target=writer, daemon=True),
    ]
    for thread in threads:
        thread.start()
    reason = "COMPLETED"
    deadline = start + timeout
    while True:
        if overflow.is_set():
            reason = "OUTPUT_BOUND"
            break
        if io_failed.is_set():
            reason = "PIPE_FAILURE"
            break
        if time.monotonic() >= deadline:
            reason = "PROCESS_TIMEOUT"
            break
        if p.poll() is not None and all(not t.is_alive() for t in threads):
            break
        time.sleep(0.01)
    if reason != "COMPLETED":
        _kill(p)
    try:
        p.wait(timeout=1)
    except subprocess.TimeoutExpired:
        _kill(p)
        reason = "PROCESS_TERMINATION_UNKNOWN"
    # Avoid unbounded join: descendants might retain inherited pipe handles.
    for thread in threads:
        thread.join(0.05)
    if any(t.is_alive() for t in threads) and reason == "COMPLETED":
        reason = "PIPE_TERMINATION_UNKNOWN"
    if reason == "COMPLETED" and p.returncode != 0:
        reason = "NONZERO_EXIT"
    return _Capture(True, reason, bytes(stdout), p.returncode, int((time.monotonic()-start)*1000))


def _unique_dict(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate event field")
        out[key] = value
    return out


def _objects(raw: bytes) -> list[dict]:
    lines = raw.decode("utf-8", "strict").splitlines()
    if not lines or len(lines) > 4096 or any(not x.strip() for x in lines):
        raise ValueError("invalid JSONL")
    def bad_constant(value):
        raise ValueError("invalid JSON literal")
    events = [json.loads(x, object_pairs_hook=_unique_dict, parse_constant=bad_constant) for x in lines]
    if any(type(x) is not dict or type(x.get("type")) is not str for x in events):
        raise ValueError("invalid event")
    return events


def _text(text: object) -> str:
    if type(text) is not str or not text.strip() or len(text.encode("utf-8")) > MAX_TEXT_BYTES:
        raise ValueError("invalid final text")
    if "\x00" in text:
        raise ValueError("NUL in text")
    return text


# Explicit v0.179.0 JSONL schema categories. Unknown strings are never retained.
_CODEX_EVENT_TYPES=frozenset({"thread.started","turn.started","turn.completed","turn.failed","item.started","item.updated","item.completed","error"})
_CODEX_ITEM_TYPES=frozenset({"agent_message","reasoning","command_execution","file_change","mcp_tool_call","tool_call","function_call_output","hook_prompt","sub_agent_activity","collab_tool_call","web_search","todo_list","error"})
_CODEX_BRANCHES=frozenset({"JSONL_INVALID","SHORT_OR_MISSING_TURN","START_ENVELOPE","TERMINAL_ENVELOPE","THREAD_ID_INVALID","EXTRA_TURN_EVENT","TOP_LEVEL_ERROR","EVENT_REJECTED","ITEM_SHAPE","WARNING_UNVERIFIED","ITEM_REJECTED","ITEM_ID_INVALID","FINAL_TEXT_INVALID","FINAL_MISSING"})

def _codex_category(value, allowed):
    if value is None:return "NONE"
    return value if type(value) is str and value in allowed else "UNKNOWN"

_CODEX_SLOTS=frozenset({"NONE","FIRST","SECOND","TERMINAL"})
_CODEX_SEVERITIES=frozenset({"NONE","WARNING","ABSENT","UNKNOWN"})
_CODEX_NOTICE_CLASSES=frozenset({"NONE","EVENT_LOSS","GOAL_TIMEOUT","UNCLASSIFIED"})

class _CodexParseError(ValueError):
    def __init__(self, branch, event=None, slot="NONE"):
        super().__init__(branch)
        assert branch in _CODEX_BRANCHES and slot in _CODEX_SLOTS
        event=event if type(event) is dict else {}
        item=event.get("item")
        item=item if type(item) is dict else {}
        severity,notice="NONE","NONE"
        if item.get("type")=="error":
            severity="ABSENT" if item.get("severity") is None else ("WARNING" if item.get("severity")=="warning" else "UNKNOWN")
            notice="UNCLASSIFIED"
            message=item.get("message")
            # Exact tagged-source diagnostics, not permission to ignore a notice.
            # Do not persist the message, dropped count, or unknown strings.
            if severity=="WARNING" and type(message) is str:
                if re.fullmatch(r"in-process app-server event stream lagged; dropped [0-9]{1,20} events",message):notice="EVENT_LOSS"
                elif message=="Timed out waiting for the next goal turn to start.":notice="GOAL_TIMEOUT"
        self.diagnostic={"branch":branch,"event_kind":_codex_category(event.get("type"),_CODEX_EVENT_TYPES),"item_kind":_codex_category(item.get("type"),_CODEX_ITEM_TYPES),"envelope_slot":slot,"error_severity":severity,"notice_class":notice}

def _parse_codex(raw: bytes) -> str:
    try:events=_objects(raw)
    except (ValueError,UnicodeError,RecursionError,OverflowError):raise _CodexParseError("JSONL_INVALID") from None
    if len(events)<4:
        raise _CodexParseError("SHORT_OR_MISSING_TURN",events[-1] if events else None)
    if events[0]["type"]!="thread.started":raise _CodexParseError("START_ENVELOPE",events[0],"FIRST")
    if events[-1]["type"]!="turn.completed":raise _CodexParseError("TERMINAL_ENVELOPE",events[-1],"TERMINAL")
    thread=events[0].get("thread_id")
    if type(thread) is not str or not thread:raise _CodexParseError("THREAD_ID_INVALID",events[0])
    # Official v0.179 emits nonfatal config/deprecation warnings before
    # turn.started. Keep only the actual single completed text turn. A
    # pre-turn warning is never a receipt or authority, and lost events,
    # goal timeout, malformed/duplicate items and in-turn warnings still hold.
    index=1
    completed=set()
    while index<len(events)-1 and events[index]["type"]!="turn.started":
        event=events[index];item=event.get("item")
        safe=(event["type"]=="item.completed" and type(item) is dict and
              set(item)=={"id","type","severity","message"} and item["type"]=="error" and
              item["severity"]=="warning" and type(item["id"]) is str and bool(item["id"]) and
              item["id"] not in completed and type(item["message"]) is str and
              "in-process app-server event stream lagged" not in item["message"].lower() and
              "timed out waiting for the next goal turn" not in item["message"].lower())
        if not safe:raise _CodexParseError("START_ENVELOPE",event,"SECOND")
        completed.add(item["id"]);index+=1
    if index>=len(events)-1:raise _CodexParseError("SHORT_OR_MISSING_TURN",events[-1])
    texts=[]
    for event in events[index+1:-1]:
        kind=event["type"]
        if kind in {"thread.started","turn.started","turn.completed","turn.failed"}:raise _CodexParseError("EXTRA_TURN_EVENT",event)
        if kind=="error":raise _CodexParseError("TOP_LEVEL_ERROR",event)
        if kind not in {"item.started","item.updated","item.completed"}:raise _CodexParseError("EVENT_REJECTED",event)
        item=event.get("item")
        if type(item) is not dict:raise _CodexParseError("ITEM_SHAPE",event)
        # Even a typed warning can mean skipped events; origin absent on wire.
        if item.get("type")=="error" and item.get("severity")=="warning":
            raise _CodexParseError("WARNING_UNVERIFIED",event)
        if type(item.get("type")) is not str or item.get("type") not in {"agent_message","reasoning"}:raise _CodexParseError("ITEM_REJECTED",event)
        ident=item.get("id")
        if type(ident) is not str or not ident or ident in completed:raise _CodexParseError("ITEM_ID_INVALID",event)
        if kind=="item.completed":
            completed.add(ident)
            if item["type"]=="agent_message":
                try:texts.append(_text(item.get("text")))
                except (ValueError,UnicodeError,RecursionError,OverflowError):raise _CodexParseError("FINAL_TEXT_INVALID",event) from None
    if not texts:raise _CodexParseError("FINAL_MISSING")
    return texts[-1]


def _parse_hermes(raw: bytes) -> str:
    events = _objects(raw)
    if len(events) < 2 or events[0]["type"] != "system" or events[0].get("subtype") != "init" or events[-1]["type"] != "result":
        raise ValueError("incomplete Hermes turn")
    session = events[0].get("session_id")
    last = events[-1]
    if type(session) is not str or not session or last.get("session_id") != session or type(last.get("exit_code")) is not int or last["exit_code"] != 0 or last.get("error") or last.get("replay_gap"):
        raise ValueError("failed or unbound Hermes turn")
    if any(x["type"] != "text" or type(x.get("text")) is not str for x in events[1:-1]):
        raise ValueError("tool or unknown event in text-only turn")
    return _text(last.get("text"))


class OfficialCLIProvider:
    """A single, caller-claimed text turn; never automatically resubmit."""
    def __init__(self, config: ProviderConfig):
        if not isinstance(config, ProviderConfig):
            raise TypeError("explicit ProviderConfig required")
        self.config = config

    def run(self, prompt: str, *, cwd: Path, request_id: str) -> ProviderResult:
        request_id = _safe_request_id(request_id)
        if type(prompt) is not str:
            raise ValueError("prompt must be text")
        raw = prompt.encode("utf-8")
        kind = self.config.kind if self.config.kind in ("codex", "hermes","codex_app_server") else "unsupported"
        if not raw or len(raw) > MAX_PROMPT_BYTES or "\x00" in prompt:
            return _receipt(request_id, raw, kind, HOLD_LOCAL_CONFIG, "PROMPT_BOUND", launched=False)
        if self.config.enabled is not True:
            return _receipt(request_id, raw, kind, DISABLED, "OWNER_PROVIDER_NOT_ENABLED", launched=False)
        try:
            path, root = self.config.validated()
            work = _absolute_path(cwd, file=False)
            if not work.is_relative_to(root):
                raise ValueError("workspace outside approved root")
            if kind=="codex_app_server":
                from .app_server_provider import run_provider
                return run_provider(self.config,path,work,prompt,request_id)
            argv = _command(self.config, path)
        except (ValueError, OSError, TypeError):
            return _receipt(request_id, raw, kind, HOLD_LOCAL_CONFIG, "OWNER_CONFIG_OR_PATH_REFUSED", launched=False)
        # One official read-only included-allowance observation at the actual
        # send boundary. Both subprocesses use the same pinned executable,
        # workspace cwd and frozen local home/environment. No prompt or account
        # credential is passed to the allowance RPC. Concurrent account changes
        # are unsupported in this owner-controlled isolated CLI home.
        env = None
        if kind == "hermes":
            try:
                env = _hermes_text_environment()
            except (ValueError, OSError, TypeError, UnicodeError, RecursionError):
                return _receipt(request_id, raw, kind, HOLD_LOCAL_CONFIG,
                                "OWNER_CONFIG_OR_PATH_REFUSED", launched=False)
        if kind == "codex":
            from .app_server_provider import read_only_allowance,PROVEN_RESERVE_REFUSAL
            env = _environment(kind)
            home_key = next((k for k in env if k.upper() == "CODEX_HOME"), "CODEX_HOME")
            try:
                if home_key not in env:
                    env[home_key] = str(Path.home() / ".codex")
                if not Path(env[home_key]).is_absolute():
                    raise ValueError("explicit absolute local Codex home required")
                admitted = read_only_allowance(self.config, path, work, env)
            except (ValueError, OSError, TypeError):
                admitted = False
            if not admitted:
                result=_receipt(request_id, raw, kind, HOLD_LOCAL_CONFIG,
                                "APP_SERVER_ALLOWANCE_REFUSED", launched=False)
                if admitted is PROVEN_RESERVE_REFUSAL:
                    result.receipt["allowance_refusal_proof"]="OFFICIAL_RESERVE_REFUSED"
                return result
        capture = _run_bounded(argv, raw, cwd=work, kind=kind, timeout=self.config.timeout_seconds,
                               max_bytes=self.config.max_output_bytes, env=env)
        if not capture.launched:
            return _receipt(request_id, raw, kind, HOLD_LOCAL_CONFIG, capture.reason, launched=False,
                            elapsed_ms=capture.elapsed_ms)
        if capture.reason != "COMPLETED" or capture.returncode != 0:
            return _receipt(request_id, raw, kind, HOLD_UNKNOWN_SEND, capture.reason, launched=True,
                            stdout=capture.stdout, elapsed_ms=capture.elapsed_ms, exit_code=capture.returncode)
        try:
            answer = (_parse_codex if kind == "codex" else _parse_hermes)(capture.stdout)
        except _CodexParseError as exc:
            result=_receipt(request_id, raw, kind, HOLD_UNKNOWN_SEND, "UNVERIFIED_OR_TOOL_EVENT", launched=True,
                            stdout=capture.stdout, elapsed_ms=capture.elapsed_ms, exit_code=capture.returncode)
            result.receipt["parse_diagnostic"]=exc.diagnostic
            return result
        except (ValueError, UnicodeError, RecursionError, OverflowError):
            return _receipt(request_id, raw, kind, HOLD_UNKNOWN_SEND, "UNVERIFIED_OR_TOOL_EVENT", launched=True,
                            stdout=capture.stdout, elapsed_ms=capture.elapsed_ms, exit_code=capture.returncode)
        return _receipt(request_id, raw, kind, VERIFIED_OUTPUT, "STRUCTURED_TEXT_TURN_COMPLETED", launched=True,
                        output=answer, stdout=capture.stdout, elapsed_ms=capture.elapsed_ms, exit_code=capture.returncode)


def provider_from_owner_config(values: dict | None):
    """Core must pass local owner-selected config, never task text or model output."""
    if values is None or values == {"enabled": False}:
        return DisabledProvider()
    config = ProviderConfig.from_owner_config(values)
    return OfficialCLIProvider(config) if config.enabled is True else DisabledProvider()


def config_from_env():
    """Optional explicit local selection; no provider API-key environment reads."""
    if os.environ.get("ELYSION_PROVIDER_ENABLED") != "1":
        return DisabledProvider()
    values = {
        "enabled": True, "kind": os.environ.get("ELYSION_PROVIDER_KIND", ""),
        "executable": os.environ.get("ELYSION_PROVIDER_EXECUTABLE", ""),
        "executable_sha256": os.environ.get("ELYSION_PROVIDER_EXECUTABLE_SHA256", ""),
        "workspace_root": os.environ.get("ELYSION_PROVIDER_WORKSPACE_ROOT", ""),
        "isolation_policy": os.environ.get("ELYSION_PROVIDER_ISOLATION_POLICY", ""),
        "model": os.environ.get("ELYSION_PROVIDER_MODEL") or None,
        "provider": os.environ.get("ELYSION_HERMES_PROVIDER") or None,
        "reserve_percent": int(os.environ.get("ELYSION_PROVIDER_RESERVE_PERCENT", "10")),
    }
    return provider_from_owner_config(values)
