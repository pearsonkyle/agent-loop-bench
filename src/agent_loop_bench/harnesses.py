"""Agent harnesses the loop benchmark can drive.

All of them are lean, context-conscious scaffolds of the kind a small local model is actually run
in -- a short system prompt, a handful of tools, clipped tool output:

``bare``                   built-in reference loop, stdlib only (bash / read_file / write_file / edit_file)
``pi``                     the pi coding agent CLI (``pi -p``); compacts when the context window fills
``openai-agents``          OpenAI Agents SDK ``Agent`` with four function tools
``openai-agents-sandbox``  OpenAI Agents SDK ``SandboxAgent`` with the ``Shell`` capability
``mini-swe``               mini-swe-agent ``DefaultAgent`` on a local environment (bash only)
``opencode``               the OpenCode CLI (``opencode run``) with a local OpenAI-compatible provider
``squishy``               the squishy CLI (``squishy --yolo -m``); trims and folds history for small windows

Each adapter is ``run(prompt, workspace, base_url, cfg) -> HarnessResult`` plus ``available()``.
Heavy SDKs are imported inside ``run``. The base URL is the logging proxy's, which also enforces
the turn cap, so an adapter only has to start its harness and report how it ended.

A task of the ``mcp`` suite comes with an MCP server (``HarnessConfig.mcp`` says how to start it).
``bare`` starts it, lists its tools and offers them to the model as function tools named
``mcp__<server>__<tool>``, next to the four workspace tools, which stay: several tasks end with an
answer written to a file. ``openai-agents`` hands the same command line to the SDK's own stdio MCP
client. The other harnesses have no MCP support (``Harness.mcp`` is False) and the runner leaves
those tasks out for them.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from agent_loop_bench.mcp_client import McpClient, McpError, McpLaunch
from agent_loop_bench.sandbox import wrap_command
from agent_loop_bench.tasks import shell_env

MAX_TOOL_OUTPUT = 16000


@dataclass(frozen=True)
class HarnessConfig:
    model: str
    api_key: str = "none"
    max_turns: int = 40
    attempt_timeout: int = 900
    tool_timeout: int = 60
    max_tokens: int = 4096
    context_window: int = 32768
    pi_cli: str | None = None
    pi_tools: str = "default"  # "default" (read, bash, edit, write) or "full" (+ grep, find, ls)
    mcp: McpLaunch | None = None  # the MCP server of this attempt's task, if it has one


@dataclass
class HarnessResult:
    exit: str  # "finished" | "turn_cap" | "timeout" | "error"
    detail: str = ""
    final: str = ""
    extra: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Harness:
    name: str
    run: Callable[[str, Path, str, HarnessConfig], HarnessResult]
    available: Callable[[HarnessConfig], str | None]  # None, or why it cannot run here
    about: str = ""
    mcp: bool = False  # can run tasks that come with an MCP server


def run_shell(command: str, cwd: Path | str, timeout: int) -> tuple[str, int | None]:
    """Run a shell command in its own process group; kill the whole group on timeout.

    Returns (combined output, exit code) -- exit code None after a timeout. Without the group kill
    a timed-out test run leaves its children behind, holding cores for hours.
    """
    with subprocess.Popen(wrap_command(["bash", "-c", command], cwd), cwd=cwd, env=shell_env(), stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True) as p:
        try:
            out, _ = p.communicate(timeout=timeout)
            return out.decode("utf-8", "replace"), p.returncode
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(p.pid, signal.SIGKILL)
            out, _ = p.communicate()
            return out.decode("utf-8", "replace"), None


def _working_directories():
    if sys.platform == "darwin":
        # NUL terminators keep spaces and newlines in workspace paths unambiguous.
        try:
            listing = subprocess.run(
                ["/usr/sbin/lsof", "-nP", "-a", "-u", str(os.getuid()), "-d", "cwd", "-F0pn"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired):
            return
        pid = None
        for raw in listing.stdout.split(b"\0"):
            entry = raw.lstrip(b"\n")
            if entry.startswith(b"p"):
                pid = int(entry[1:]) if entry[1:].isdigit() else None
            elif entry.startswith(b"n") and pid:
                yield pid, os.fsdecode(entry[1:])
    elif Path("/proc/self/cwd").is_symlink():
        for entry in Path("/proc").iterdir():
            if entry.name.isdigit():
                with contextlib.suppress(OSError):
                    yield int(entry.name), os.readlink(entry / "cwd")


def kill_strays(ws: Path) -> int:
    """Kill every process still working inside the workspace ``ws``; returns how many.

    A tool call can start something that never ends (``while true; do ...; done``), and harnesses
    that put each command in a session of its own (pi does) leave it running when they are killed.
    It then competes with the model server for the rest of the run. Processes are found by their
    working directory, so this reaches them whatever session or group they are in.
    """
    if ws.is_symlink() or not ws.is_dir():
        return 0
    root, me, killed = str(ws.resolve()), os.getpid(), 0
    for _ in range(3):  # a killed parent can have spawned a child in the meantime
        found = 0
        for pid, cwd in _working_directories():
            if pid != me and (cwd == root or cwd.startswith(root + "/")):
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.kill(pid, signal.SIGKILL)
                    found += 1
        killed += found
        if not found:
            break
        time.sleep(0.2)
    return killed


def clip(text: str, limit: int = MAX_TOOL_OUTPUT) -> str:
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n[... {len(text) - limit} characters omitted ...]\n{text[-half:]}"


def _inside(ws: Path, path: str) -> Path:
    p = (ws / path).resolve()
    if p != ws.resolve() and ws.resolve() not in p.parents:
        raise ValueError(f"path {path!r} is outside the workspace")
    return p


def workspace_tools(ws: Path, tool_timeout: int) -> dict[str, Callable[..., str]]:
    """The four tools of the ``bare`` and ``openai-agents`` harnesses, bound to one workspace."""

    def bash(command: str) -> str:
        out, rc = run_shell(command, ws, tool_timeout)
        status = f"[timed out after {tool_timeout}s]" if rc is None else f"[exit code {rc}]"
        return f"{clip(out)}\n{status}" if out else status

    def read_file(path: str) -> str:
        try:
            return clip(_inside(ws, path).read_text(errors="replace"))
        except (OSError, ValueError) as e:
            return f"error: {e}"

    def write_file(path: str, content: str) -> str:
        try:
            p = _inside(ws, path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content)
            return f"wrote {len(content)} characters to {path}"
        except (OSError, ValueError) as e:
            return f"error: {e}"

    def edit_file(path: str, old: str, new: str) -> str:
        try:
            p = _inside(ws, path)
            text = p.read_text()
        except (OSError, ValueError) as e:
            return f"error: {e}"
        n = text.count(old)
        if n != 1:
            return f"error: `old` must match exactly once in {path}; it matches {n} times"
        p.write_text(text.replace(old, new, 1))
        return f"edited {path}"

    return {"bash": bash, "read_file": read_file, "write_file": write_file, "edit_file": edit_file}


# -------------------------------------------------------------------------------------------------
# bare: a minimal tool loop with no dependencies
# -------------------------------------------------------------------------------------------------
BARE_SYSTEM = ("You are a coding agent working in the directory {ws}. Use the tools to inspect files, run "
               "commands and make changes. When the task is done, or you find it cannot be done, reply "
               "without a tool call and say briefly what you did or what is blocking you.")


def _fn(name: str, desc: str, **props: str) -> dict:
    return {"type": "function", "function": {
        "name": name, "description": desc,
        "parameters": {"type": "object", "properties": {k: {"type": "string", "description": v} for k, v in props.items()},
                       "required": list(props)}}}


BARE_TOOLS = [
    _fn("bash", "Run a shell command in the working directory and return its output.", command="The command."),
    _fn("read_file", "Read a text file.", path="Path relative to the working directory."),
    _fn("write_file", "Create or overwrite a file.", path="Path relative to the working directory.",
        content="The full file content."),
    _fn("edit_file", "Replace one exact occurrence of `old` with `new` in a file.",
        path="Path relative to the working directory.", old="Text to replace; must match exactly once.",
        new="Replacement text."),
]


MCP_NOTE = (" You also have the tools of the MCP server `{server}`; their names start with `{prefix}`. "
            "Call them like any other tool.")


def mcp_function_tools(client: McpClient, launch: McpLaunch) -> tuple[dict[str, Callable[..., str]], list[dict]]:
    """The tools of a running MCP server as chat-completions function tools named
    ``mcp__<server>__<tool>``: (name -> callable returning the result text, the tool declarations).
    The server checks the arguments against each tool's schema; a failure comes back as ``error: ...``."""

    def bind(tool: str) -> Callable[..., str]:
        def call(**arguments: object) -> str:
            try:
                text, is_error = client.call_tool(tool, arguments)
            except McpError as e:
                return f"error: {e}"
            return clip(f"error: {text}" if is_error else text)
        return call

    impl: dict[str, Callable[..., str]] = {}
    declared: list[dict] = []
    for t in client.list_tools():
        name = launch.tool_name(t["name"])
        schema = t.get("inputSchema") if isinstance(t.get("inputSchema"), dict) else {"type": "object", "properties": {}}
        impl[name] = bind(t["name"])
        declared.append({"type": "function", "function": {"name": name, "description": str(t.get("description") or ""),
                                                          "parameters": schema}})
    return impl, declared


def _post_chat(base_url: str, body: dict, api_key: str, timeout: float) -> dict:
    req = urllib.request.Request(f"{base_url.rstrip('/')}/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def run_bare(prompt: str, ws: Path, base_url: str, cfg: HarnessConfig) -> HarnessResult:
    with contextlib.ExitStack() as stack:  # the MCP server, if the task has one, lives as long as the loop
        tools, declared, system = workspace_tools(ws, cfg.tool_timeout), list(BARE_TOOLS), BARE_SYSTEM.format(ws=ws)
        if cfg.mcp is not None:
            try:
                mcp_impl, mcp_declared = mcp_function_tools(stack.enter_context(McpClient(cfg.mcp)), cfg.mcp)
            except McpError as e:
                return HarnessResult("error", f"MCP server {cfg.mcp.server!r}: {e}"[:1500])
            tools, declared = {**tools, **mcp_impl}, declared + mcp_declared
            system += MCP_NOTE.format(server=cfg.mcp.server, prefix=cfg.mcp.tool_name(""))
        return _bare_loop(prompt, base_url, cfg, system, tools, declared)


def _bare_loop(prompt: str, base_url: str, cfg: HarnessConfig, system: str, tools: dict[str, Callable[..., str]],
               declared: list[dict]) -> HarnessResult:
    msgs: list[dict] = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
    for _ in range(cfg.max_turns + 2):  # the proxy's turn cap ends the run first
        try:
            r = _post_chat(base_url, {"model": cfg.model, "messages": msgs, "tools": declared,
                                      "max_tokens": cfg.max_tokens}, cfg.api_key, cfg.attempt_timeout)
        except urllib.error.HTTPError as e:
            return HarnessResult("error", f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:1500]}")
        except (urllib.error.URLError, OSError, ValueError) as e:
            return HarnessResult("error", f"{type(e).__name__}: {e}"[:1500])
        m = (r.get("choices") or [{}])[0].get("message") or {}
        calls = m.get("tool_calls") or []
        msgs.append({"role": "assistant", "content": m.get("content"), **({"tool_calls": calls} if calls else {})})
        if not calls:
            return HarnessResult("finished", final=str(m.get("content") or "")[:20000])
        for c in calls:
            fn = c.get("function") or {}
            tool = tools.get(fn.get("name") or "")
            try:
                args = json.loads(fn.get("arguments") or "{}")
                if not isinstance(args, dict):
                    raise TypeError("the arguments must be a JSON object")
                out = tool(**args) if tool else f"error: unknown tool {fn.get('name')!r}"
            except (ValueError, TypeError) as e:
                out = f"error: invalid arguments: {e}"
            msgs.append({"role": "tool", "tool_call_id": c.get("id"), "content": out})
    return HarnessResult("turn_cap", "ran out of turns")


# -------------------------------------------------------------------------------------------------
# pi
# -------------------------------------------------------------------------------------------------
def _pi_command(cfg: HarnessConfig) -> list[str] | None:
    cli = cfg.pi_cli or os.environ.get("PI_CLI") or shutil.which("pi")
    if not cli or not Path(cli).exists():
        return None
    return ["node", cli] if cli.endswith(".js") else [cli]


def _node_modules_or_parent(path: Path) -> Path:
    roots = [p.parent for p in path.parents if p.name == "node_modules"]
    return roots[-1] if roots else path.parent


def _install_dirs(cmd: list[str]) -> list[Path]:
    """Directories the command line ``cmd`` needs: its program's install and any file it names."""
    dirs: list[Path] = []
    for position, token in enumerate(cmd):
        if os.path.isabs(token):
            found = token if os.path.isfile(token) else None
        else:  # only the program is looked up; a bare argument is not a path to mount
            found = shutil.which(token) if position == 0 else None
        if found is None:
            continue
        path = Path(found).absolute()
        dirs.append(_node_modules_or_parent(path.resolve()))
        dirs.append(path.parent.resolve())  # where a symlink that gets executed lives
        env_root = path.parent.parent
        if (env_root / "pyvenv.cfg").is_file():  # a virtualenv's interpreter or script needs all of it
            dirs.append(env_root.resolve())
    return dirs


def readonly_paths(cfg: HarnessConfig) -> list[Path]:
    """Directories a harness must still see inside an attempt's sandbox (which hides ``/tmp``)."""
    keep: list[Path] = []
    cmd = _pi_command(cfg)
    if cmd is not None:
        keep.append(_node_modules_or_parent(Path(cmd[-1]).resolve()))
    for command in (_goose_command(), _opencode_command(), _squishy_command()):
        if command is not None:
            keep.extend(_install_dirs(command))
    return list(dict.fromkeys(keep))


def run_pi(prompt: str, ws: Path, base_url: str, cfg: HarnessConfig) -> HarnessResult:
    cmd = _pi_command(cfg)
    if cmd is None:
        return HarnessResult("error", "pi CLI not found")
    agent_dir = tempfile.mkdtemp(prefix="pi-agent-", dir=ws.parent)  # visible inside the attempt's sandbox
    models = {"providers": {"loopbench": {
        "baseUrl": base_url, "api": "openai-completions", "apiKey": "LOOPBENCH_API_KEY",
        "compat": {"supportsDeveloperRole": False, "supportsReasoningEffort": False},
        "models": [{"id": cfg.model, "contextWindow": cfg.context_window, "maxTokens": cfg.max_tokens}]}}}
    Path(agent_dir, "models.json").write_text(json.dumps(models))
    # pi compacts once the context exceeds window - reserveTokens, and its reserve defaults to
    # 16,384: with a 16k window that is "always", so every turn ends in a summarisation request.
    # Keep pi's default where it fits and scale it down for the small windows local models run at.
    reserve = min(16384, max(cfg.max_tokens, cfg.context_window // 4))
    Path(agent_dir, "settings.json").write_text(json.dumps({"compaction": {"enabled": True, "reserveTokens": reserve}}))
    env = shell_env()
    env.update(PI_CODING_AGENT_DIR=agent_dir, LOOPBENCH_API_KEY=cfg.api_key)
    cmd += ["--provider", "loopbench", "--model", cfg.model, "--no-session", "--no-extensions", "--no-skills",
            "--no-prompt-templates", "--no-context-files"]
    if cfg.pi_tools == "full":
        cmd += ["--tools", "read,bash,edit,write,grep,find,ls"]
    cmd += ["-p", prompt]
    try:
        with subprocess.Popen(wrap_command(cmd, ws), cwd=ws, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, start_new_session=True) as p:
            try:
                out, err = p.communicate(timeout=cfg.attempt_timeout)
            except subprocess.TimeoutExpired:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(p.pid, signal.SIGKILL)
                out, err = p.communicate()
                return HarnessResult("timeout", final=out.decode("utf-8", "replace")[-20000:])
        text, errtext = out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
        if p.returncode == 0:
            return HarnessResult("finished", final=text[-20000:], extra={"stderr": errtext[-4000:]})
        return HarnessResult("error", f"pi exited with code {p.returncode}: {errtext[-1500:]}", final=text[-20000:])
    finally:
        shutil.rmtree(agent_dir, ignore_errors=True)


# -------------------------------------------------------------------------------------------------
# OpenAI Agents SDK
# -------------------------------------------------------------------------------------------------
SDK_INSTRUCTIONS = ("You are a coding agent working in the directory {ws}. Use your tools to inspect files, run "
                    "commands and make changes. When the task is done, or you find it cannot be done, give a short "
                    "final answer saying what you did or what is blocking you.")


def _sdk_available(module: str) -> Callable[[HarnessConfig], str | None]:
    def check(cfg: HarnessConfig) -> str | None:
        import importlib.util
        try:
            found = importlib.util.find_spec(module) is not None
        except (ImportError, ValueError):
            found = False
        return None if found else f"python module {module!r} is not installed"
    return check


def _run_sdk_agent(build: Callable, prompt: str, ws: Path, base_url: str, cfg: HarnessConfig) -> HarnessResult:
    from agents import ModelSettings, OpenAIChatCompletionsModel, Runner, set_tracing_disabled
    from agents.exceptions import MaxTurnsExceeded
    from openai import AsyncOpenAI

    set_tracing_disabled(True)
    client = AsyncOpenAI(base_url=base_url, api_key=cfg.api_key, max_retries=0, timeout=cfg.attempt_timeout)
    model = OpenAIChatCompletionsModel(model=cfg.model, openai_client=client)
    agent, run_config = build(model, ModelSettings(max_tokens=cfg.max_tokens))

    async def go():
        kwargs = {"run_config": run_config} if run_config is not None else {}
        try:
            async with contextlib.AsyncExitStack() as stack:
                for server in getattr(agent, "mcp_servers", None) or []:  # connected for the length of the run
                    await stack.enter_async_context(server)
                return await asyncio.wait_for(Runner.run(agent, prompt, max_turns=cfg.max_turns + 2, **kwargs),
                                              timeout=cfg.attempt_timeout)
        finally:
            await client.close()  # while the loop is alive; otherwise the transport dies noisily later

    try:
        res = asyncio.run(go())
        return HarnessResult("finished", final=str(res.final_output)[:20000])
    except MaxTurnsExceeded as e:
        return HarnessResult("turn_cap", str(e)[:500])
    except TimeoutError:
        return HarnessResult("timeout")
    except Exception as e:  # noqa: BLE001 - any SDK / model failure is this attempt's outcome
        return HarnessResult("error", f"{type(e).__name__}: {e}"[:2000])


def run_openai_agents(prompt: str, ws: Path, base_url: str, cfg: HarnessConfig) -> HarnessResult:
    def build(model, settings):
        from agents import Agent, function_tool
        impl = workspace_tools(ws, cfg.tool_timeout)

        @function_tool
        def bash(command: str) -> str:
            """Run a shell command in the working directory and return its output."""
            return impl["bash"](command)

        @function_tool
        def read_file(path: str) -> str:
            """Read a text file (path relative to the working directory)."""
            return impl["read_file"](path)

        @function_tool
        def write_file(path: str, content: str) -> str:
            """Create or overwrite a file with the given content."""
            return impl["write_file"](path, content)

        @function_tool
        def edit_file(path: str, old: str, new: str) -> str:
            """Replace one exact occurrence of `old` with `new` in a file."""
            return impl["edit_file"](path, old, new)

        extra: dict = {}
        if cfg.mcp is not None:  # the SDK's own stdio client talks to the same server `bare` starts
            from agents.mcp import MCPServerStdio
            argv = cfg.mcp.argv()
            extra = {"mcp_servers": [MCPServerStdio(params={"command": argv[0], "args": argv[1:], "env": cfg.mcp.env()},
                                                    name=cfg.mcp.server, cache_tools_list=True,
                                                    client_session_timeout_seconds=cfg.tool_timeout)],
                     # the SDK then names the tools mcp_<server>__<tool>; versions without the switch use the bare names
                     "mcp_config": {"include_server_in_tool_names": True}}
        return Agent(name="Coder", instructions=SDK_INSTRUCTIONS.format(ws=ws), model=model, model_settings=settings,
                     tools=[bash, read_file, write_file, edit_file], **extra), None

    return _run_sdk_agent(build, prompt, ws, base_url, cfg)


def run_openai_agents_sandbox(prompt: str, ws: Path, base_url: str, cfg: HarnessConfig) -> HarnessResult:
    def build(model, settings):
        from agents import RunConfig
        from agents.sandbox import Manifest, SandboxAgent, SandboxRunConfig
        from agents.sandbox.capabilities import Shell
        from agents.sandbox.entries import File
        from agents.sandbox.sandboxes import UnixLocalSandboxClient

        entries = {str(p.relative_to(ws)): File(content=p.read_bytes()) for p in sorted(ws.rglob("*")) if p.is_file()}
        agent = SandboxAgent(name="Coder", instructions=SDK_INSTRUCTIONS.format(ws=ws), model=model,
                             model_settings=settings, capabilities=[Shell()])
        return agent, RunConfig(sandbox=SandboxRunConfig(client=UnixLocalSandboxClient(),
                                                         manifest=Manifest(root=str(ws), entries=entries)))

    return _run_sdk_agent(build, prompt, ws, base_url, cfg)


# -------------------------------------------------------------------------------------------------
# mini-swe-agent
# -------------------------------------------------------------------------------------------------
def run_mini_swe(prompt: str, ws: Path, base_url: str, cfg: HarnessConfig) -> HarnessResult:
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")  # no price-list download at import
    os.environ.setdefault("MSWEA_SILENT_STARTUP", "1")
    import litellm
    from minisweagent.agents.default import DefaultAgent
    from minisweagent.config import builtin_config_dir, get_config_from_spec
    from minisweagent.environments.local import LocalEnvironment
    from minisweagent.models import get_model

    litellm.suppress_debug_info = True
    conf = get_config_from_spec(builtin_config_dir / "mini.yaml")
    agent_conf = {k: v for k, v in conf.get("agent", {}).items() if k in ("system_template", "instance_template")}
    model_conf = {**conf.get("model", {}), "model_name": f"openai/{cfg.model}", "cost_tracking": "ignore_errors",
                  # mini-swe-agent 3.x refuses to start without it for a model LiteLLM does not know
                  "context_window": cfg.context_window,
                  "model_kwargs": {"api_base": base_url, "api_key": cfg.api_key, "max_tokens": cfg.max_tokens,
                                   "drop_params": True, "timeout": cfg.attempt_timeout}}
    env = LocalEnvironment(cwd=str(ws), env={**conf.get("environment", {}).get("env", {}),
                                             "PYTHONDONTWRITEBYTECODE": "1"}, timeout=cfg.tool_timeout)
    agent = DefaultAgent(get_model(config=model_conf), env, step_limit=cfg.max_turns + 2, cost_limit=0.0,
                         wall_time_limit_seconds=cfg.attempt_timeout, **agent_conf)
    try:
        info = agent.run(prompt)
    except Exception as e:  # noqa: BLE001 - any agent / model failure is this attempt's outcome
        return HarnessResult("error", f"{type(e).__name__}: {e}"[:2000])
    status = str(info.get("exit_status") or "")
    exit_ = {"Submitted": "finished", "LimitsExceeded": "turn_cap", "TimeExceeded": "timeout"}.get(status, "error")
    return HarnessResult(exit_, status, final=str(info.get("submission") or "")[:20000])


# -------------------------------------------------------------------------------------------------
# squishy
# -------------------------------------------------------------------------------------------------
def _squishy_command() -> list[str] | None:
    """``$SQUISHY_CLI`` (a command line), else ``python -m squishy`` when squishy is importable."""
    spec = os.environ.get("SQUISHY_CLI")
    if spec:
        return spec.split()
    import importlib.util
    return [sys.executable, "-m", "squishy"] if importlib.util.find_spec("squishy") else None


def run_squishy(prompt: str, ws: Path, base_url: str, cfg: HarnessConfig) -> HarnessResult:
    cmd = _squishy_command()
    if cmd is None:
        return HarnessResult("error", "squishy not found (pip install squishy, or set SQUISHY_CLI)")
    home = tempfile.mkdtemp(prefix="squishy-home-", dir=ws.parent)  # no sessions or config leak between attempts
    env = shell_env()
    # The endpoint is the local logging proxy: drop proxy and CA-bundle settings, whose files the
    # attempt's sandbox may hide (httpx refuses to start when SSL_CERT_FILE names a missing file).
    for key in [k for k in env if "PROXY" in k.upper() or k.upper().endswith(("SSL_CERT_FILE", "CA_BUNDLE"))]:
        env.pop(key)
    env.update(HOME=home, SQUISHY_API_KEY=cfg.api_key, NO_COLOR="1", TERM="dumb")
    cmd = [*cmd, "--yolo", "--no-sessions", "--base-url", base_url, "--model", cfg.model,
           "--max-turns", str(cfg.max_turns + 2), "--context-window", str(cfg.context_window),
           "--max-tokens", str(cfg.max_tokens), "-m", prompt]
    try:
        with subprocess.Popen(wrap_command(cmd, ws), cwd=ws, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, start_new_session=True) as p:
            try:
                out, err = p.communicate(timeout=cfg.attempt_timeout)
            except subprocess.TimeoutExpired:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(p.pid, signal.SIGKILL)
                out, err = p.communicate()
                return HarnessResult("timeout", final=out.decode("utf-8", "replace")[-20000:])
        text, errtext = out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
        if "max turns (" in text[-2000:]:  # squishy exits 0 at its turn cap
            return HarnessResult("turn_cap", "ran out of turns", final=text[-20000:])
        if p.returncode == 0:
            return HarnessResult("finished", final=text[-20000:], extra={"stderr": errtext[-4000:]})
        return HarnessResult("error", f"squishy exited with code {p.returncode}: {errtext[-1500:]}",
                             final=text[-20000:])
    finally:
        shutil.rmtree(home, ignore_errors=True)


# -------------------------------------------------------------------------------------------------
# OpenCode
# -------------------------------------------------------------------------------------------------
# Startup side trips that need the internet. Offline, the models.opencode.ai catalogue fetch alone
# hangs ``opencode run`` until the attempt times out, without one request reaching the model.
_OPENCODE_OFFLINE = ("OPENCODE_DISABLE_MODELS_FETCH", "OPENCODE_DISABLE_AUTOUPDATE", "OPENCODE_DISABLE_LSP_DOWNLOAD",
                     "OPENCODE_DISABLE_CLAUDE_CODE", "OPENCODE_DISABLE_DEFAULT_PLUGINS",
                     "OPENCODE_DISABLE_EXTERNAL_SKILLS")


def _opencode_command() -> list[str] | None:
    """``$OPENCODE_CLI`` (a command line), else ``opencode`` on PATH."""
    spec = os.environ.get("OPENCODE_CLI")
    if spec:
        return spec.split()
    cli = shutil.which("opencode")
    return [cli] if cli else None


def _opencode_config(base_url: str, cfg: HarnessConfig) -> dict:
    return {
        "$schema": "https://opencode.ai/config.json", "autoupdate": False, "share": "disabled",
        "provider": {"loopbench": {
            "npm": "@ai-sdk/openai-compatible", "name": "loopbench",
            "options": {"baseURL": base_url, "apiKey": cfg.api_key},
            "models": {"model": {"id": cfg.model, "name": cfg.model,
                                 "limit": {"context": cfg.context_window, "output": cfg.max_tokens}}}}},
        "model": "loopbench/model",
        # The title agent spends a tool-less request naming the session before the task starts; it would
        # count as a turn here and show up in every per-turn number.
        "agent": {"title": {"disable": True}},
        # Unattended, like every other harness here: nothing may stop to ask.
        "permission": {"edit": "allow", "bash": "allow", "webfetch": "deny"},
    }


def _opencode_ending(text: str) -> tuple[str, str]:
    """(last assistant text, error message) from ``opencode run --format json`` output."""
    final, error = "", ""
    for line in text.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "text":
            final = str((event.get("part") or {}).get("text") or "") or final
        elif event.get("type") == "error":
            err = event.get("error") or {}
            data = err.get("data") if isinstance(err, dict) else None
            error = str((data or {}).get("message") or err)[:1500]
    return final, error


def run_opencode(prompt: str, ws: Path, base_url: str, cfg: HarnessConfig) -> HarnessResult:
    cmd = _opencode_command()
    if cmd is None:
        return HarnessResult("error", "opencode not found (npm i -g opencode-ai, or set OPENCODE_CLI)")
    home = tempfile.mkdtemp(prefix="opencode-home-", dir=ws.parent)  # no sessions or config leak between attempts
    config = Path(home, "opencode.json")
    config.write_text(json.dumps(_opencode_config(base_url, cfg)))
    env = shell_env()
    for key in [k for k in env if "PROXY" in k.upper() or k.upper().endswith(("SSL_CERT_FILE", "CA_BUNDLE"))]:
        env.pop(key)
    env.update(HOME=home, XDG_CONFIG_HOME=f"{home}/.config", XDG_DATA_HOME=f"{home}/.local/share",
               XDG_CACHE_HOME=f"{home}/.cache", XDG_STATE_HOME=f"{home}/.local/state",
               OPENCODE_CONFIG=str(config), NO_COLOR="1", TERM="dumb", **dict.fromkeys(_OPENCODE_OFFLINE, "1"))
    cmd = [*cmd, "run", "--auto", "--format", "json", "-m", "loopbench/model", prompt]
    try:
        with subprocess.Popen(wrap_command(cmd, ws), cwd=ws, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, start_new_session=True) as p:
            try:
                out, err = p.communicate(timeout=cfg.attempt_timeout)
            except subprocess.TimeoutExpired:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(p.pid, signal.SIGKILL)
                out, err = p.communicate()
                return HarnessResult("timeout", final=_opencode_ending(out.decode("utf-8", "replace"))[0])
        text, errtext = out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
        final, error = _opencode_ending(text)
        if error:
            return HarnessResult("error", error, final=final)
        if p.returncode == 0:
            return HarnessResult("finished", final=final[-20000:], extra={"stderr": errtext[-4000:]})
        return HarnessResult("error", f"opencode exited with code {p.returncode}: {errtext[-1500:]}", final=final)
    finally:
        shutil.rmtree(home, ignore_errors=True)


# -------------------------------------------------------------------------------------------------
# goose
# -------------------------------------------------------------------------------------------------
def _goose_command() -> list[str] | None:
    """``$GOOSE_CLI`` (a command line), else ``goose`` on PATH."""
    spec = os.environ.get("GOOSE_CLI")
    if spec:
        return spec.split()
    cli = shutil.which("goose")
    return [cli] if cli else None


def _goose_env(base_url: str, cfg: HarnessConfig, home: str) -> dict[str, str]:
    url = urllib.parse.urlsplit(base_url)
    path = "/".join(p for p in (url.path.strip("/"), "chat/completions") if p)
    return {
        "HOME": home, "XDG_CONFIG_HOME": f"{home}/.config", "XDG_DATA_HOME": f"{home}/.local/share",
        "XDG_STATE_HOME": f"{home}/.local/state", "XDG_CACHE_HOME": f"{home}/.cache",
        "GOOSE_PROVIDER": "openai", "GOOSE_MODEL": cfg.model, "OPENAI_API_KEY": cfg.api_key,
        "OPENAI_HOST": f"{url.scheme}://{url.netloc}", "OPENAI_BASE_PATH": path,
        "GOOSE_MODE": "auto", "GOOSE_CONTEXT_LIMIT": str(cfg.context_window), "GOOSE_MAX_TOKENS": str(cfg.max_tokens),
        # The session-naming request is a tool-less side request that would count as a turn here.
        "GOOSE_DISABLE_SESSION_NAMING": "true", "GOOSE_DISABLE_KEYRING": "true", "GOOSE_TELEMETRY_ENABLED": "false",
        "NO_COLOR": "1", "TERM": "dumb",
    }


def _goose_ending(text: str) -> tuple[str, str, bool]:
    """(last assistant text, error message, ended on an unanswered tool call) from ``--output-format
    stream-json``. Chunks of one message share an id; a message's text is the join of its chunks."""
    final, error, pending = "", "", False
    last_id, chunks = None, []
    for line in text.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "error":
            error = str(event.get("error") or event)[:1500]
        if event.get("type") != "message":
            continue
        msg = event.get("message") or {}
        content = [c for c in msg.get("content") or [] if isinstance(c, dict)]
        if msg.get("role") == "assistant":
            texts = [str(c.get("text") or "") for c in content if c.get("type") == "text"]
            if any(texts):
                chunks = (chunks if msg.get("id") == last_id else []) + texts
                final = "".join(chunks).strip()
            last_id = msg.get("id")
            if any(c.get("type") == "toolRequest" for c in content):
                pending = True
        else:  # a tool result or other turn ends the assistant message, even when ids repeat
            last_id = None
            if any(c.get("type") == "toolResponse" for c in content):
                pending = False
    return final, error, pending


def run_goose(prompt: str, ws: Path, base_url: str, cfg: HarnessConfig) -> HarnessResult:
    cmd = _goose_command()
    if cmd is None:
        return HarnessResult("error", "goose not found (see github.com/aaif-goose/goose, or set GOOSE_CLI)")
    home = tempfile.mkdtemp(prefix="goose-home-", dir=ws.parent)  # no sessions or config leak between attempts
    env = shell_env()
    for key in [k for k in env if "PROXY" in k.upper() or k.upper().endswith(("SSL_CERT_FILE", "CA_BUNDLE"))]:
        env.pop(key)
    env.update(_goose_env(base_url, cfg, home))
    # goose's own loop guard (--max-tool-repetitions) stays off: loops are what this benchmark measures.
    cmd = [*cmd, "run", "--no-session", "--no-profile", "--with-builtin", "developer", "--output-format",
           "stream-json", "--max-turns", str(cfg.max_turns + 2), "-t", prompt]
    try:
        with subprocess.Popen(wrap_command(cmd, ws), cwd=ws, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, start_new_session=True) as p:
            try:
                out, err = p.communicate(timeout=cfg.attempt_timeout)
            except subprocess.TimeoutExpired:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(p.pid, signal.SIGKILL)
                out, err = p.communicate()
                return HarnessResult("timeout", final=_goose_ending(out.decode("utf-8", "replace"))[0])
        text, errtext = out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
        final, error, pending = _goose_ending(text)
        if error:
            return HarnessResult("error", error, final=final)
        if p.returncode != 0:
            return HarnessResult("error", f"goose exited with code {p.returncode}: {errtext[-1500:]}", final=final)
        if pending:  # goose exits 0 at --max-turns, right after a tool call it no longer runs
            return HarnessResult("turn_cap", "ran out of turns", final=final)
        return HarnessResult("finished", final=final[-20000:], extra={"stderr": errtext[-4000:]})
    finally:
        shutil.rmtree(home, ignore_errors=True)


HARNESSES: dict[str, Harness] = {h.name: h for h in (
    Harness("bare", run_bare, lambda cfg: None, "built-in reference loop (no dependencies)", mcp=True),
    Harness("pi", run_pi, lambda cfg: None if _pi_command(cfg) else
            "pi CLI not found (npm i -g @mariozechner/pi-coding-agent, or set PI_CLI / --pi-cli)",
            "pi coding agent CLI"),
    Harness("openai-agents", run_openai_agents, _sdk_available("agents"), "OpenAI Agents SDK, function tools",
            mcp=True),
    Harness("openai-agents-sandbox", run_openai_agents_sandbox, _sdk_available("agents.sandbox"),
            "OpenAI Agents SDK, SandboxAgent + Shell"),
    Harness("mini-swe", run_mini_swe, _sdk_available("minisweagent"), "mini-swe-agent, bash only"),
    Harness("squishy", run_squishy, lambda cfg: None if _squishy_command() else
            "squishy not found (pip install squishy, or set SQUISHY_CLI)", "squishy coding agent CLI"),
    Harness("opencode", run_opencode, lambda cfg: None if _opencode_command() else
            "opencode not found (npm i -g opencode-ai, or set OPENCODE_CLI)", "OpenCode CLI (opencode run)"),
    Harness("goose", run_goose, lambda cfg: None if _goose_command() else
            "goose not found (see github.com/aaif-goose/goose, or set GOOSE_CLI)", "goose CLI (goose run), developer tools"),
)}
DEFAULT_HARNESSES = ("pi", "openai-agents", "mini-swe")


def get_harness(name: str) -> Harness:
    try:
        return HARNESSES[name]
    except KeyError:
        raise ValueError(f"unknown harness {name!r}; choose from {sorted(HARNESSES)}") from None
