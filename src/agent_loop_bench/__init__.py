"""Agent loop benchmark: how often does a model get stuck in a loop inside a real agent harness?

Small and heavily quantized models fail agentic work in a particular way: they repeat a tool call,
bounce between two of them, or generate the same line until the token cap. This package measures
that propensity for any model behind an OpenAI-compatible endpoint, in the harnesses such models
are actually run in (``alb harnesses`` lists them, a dependency-free reference loop among them),
on coding tasks and on a suite of loop traps. Two opt-in suites cover tool use through an
MCP server and fixes in small multi-file repositories.

Modules: :mod:`trajectory` (harness-agnostic view of an attempt), :mod:`detectors` (loop kinds and
the stuck / recovered verdict), :mod:`proxy` (logging, uniform turn cap, seeds), :mod:`harnesses`,
:mod:`tasks` (loader and the trap suite), :mod:`mcp_server` / :mod:`mcp_client` / :mod:`mcp_tasks` (a mock
MCP server and the ``mcp`` suite), :mod:`repo_tasks` (the ``repo`` suite), :mod:`policies` (scripted models
for the self-test),
:mod:`runner`, :mod:`sandbox`, :mod:`report`, :mod:`stats`, :mod:`monitor` (live risk of a session
going wrong), :mod:`submit` and :mod:`publish` (the public results and the leaderboard built from
them), :mod:`atif` and :mod:`harbor_jobs` (scoring Harbor trajectories), :mod:`cli`. See
``docs/guide.md``.
"""
from agent_loop_bench.detectors import LoopEvent, Thresholds, detect, judge
from agent_loop_bench.trajectory import Call, Step, Trajectory, from_proxy_log
from agent_loop_bench.version import __version__

__all__ = ["__version__", "Call", "LoopEvent", "Step", "Thresholds", "Trajectory", "detect", "from_proxy_log", "judge"]
