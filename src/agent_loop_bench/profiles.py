"""Serving profiles: the decoding knobs people reach for when a model loops, as a matrix.

"Just turn on a repetition penalty" is the usual advice for a looping model. A penalty does break
loops, but code is repetitive by nature -- closing brackets, ``if err != nil``, a lookup table --
and a penalty pushes against exactly that. The matrix runs the same tasks under each penalty, with
reasoning off and on, so the trade can be read off one table: what the knob does to loops, and
what it does to pass rate, per language.

A profile is the set of request fields forced into every request (see ``proxy.LoggingProxy``), so
one running server serves the whole matrix. Field names differ between servers:

==========  =====================================  ================================
penalty     llama.cpp (``llama-server``)           vLLM / SGLang / OpenAI-style
==========  =====================================  ================================
none        repeat 1.0, presence 0, frequency 0    repetition 1.0, presence 0, frequency 0
repeat      ``repeat_penalty``                     ``repetition_penalty``
presence    ``presence_penalty``                   ``presence_penalty``
frequency   ``frequency_penalty``                  ``frequency_penalty``
dry         ``dry_multiplier`` (DRY sampler)       not available
==========  =====================================  ================================

``none`` sets every penalty to its neutral value explicitly, because servers and model cards ship
non-neutral defaults.

Hosted APIs reject fields they do not know. ``--server openai`` therefore sends only
``presence_penalty`` / ``frequency_penalty``, and ``--thinking default`` sends no reasoning switch
at all (the model's own default applies).
"""
from __future__ import annotations

from dataclasses import dataclass

SERVERS = ("llamacpp", "vllm", "openai")
THINKING = ("off", "on", "default")
DEFAULT_PENALTIES = ("none", "repeat=1.1", "presence=1.5")


@dataclass(frozen=True)
class Profile:
    name: str
    body: dict
    thinking: bool


def penalty_fields(spec: str, server: str = "llamacpp") -> dict:
    """Request fields for one penalty spec: ``none``, ``repeat=1.1``, ``presence=1.5``,
    ``frequency=0.5`` or ``dry=0.8``. Everything not named is set to its neutral value."""
    if server not in SERVERS:
        raise ValueError(f"unknown server {server!r}; choose from {SERVERS}")
    rep = {"llamacpp": "repeat_penalty", "vllm": "repetition_penalty"}.get(server)
    out: dict = {"presence_penalty": 0.0, "frequency_penalty": 0.0}
    if rep:
        out[rep] = 1.0
    if server == "llamacpp":
        out["dry_multiplier"] = 0.0
    if spec == "none":
        return out
    kind, _, value = spec.partition("=")
    try:
        v = float(value)
    except ValueError:
        raise ValueError(f"bad penalty {spec!r}; expected e.g. repeat=1.1") from None
    key = {"repeat": rep, "presence": "presence_penalty", "frequency": "frequency_penalty",
           "dry": "dry_multiplier"}.get(kind)
    if key is None or (kind == "dry" and server != "llamacpp"):
        raise ValueError(f"penalty {spec!r} is not available on {server}")
    out[key] = v
    return out


def build_matrix(penalties: list[str], thinking: list[str], sampling: dict | None = None,
                 server: str = "llamacpp") -> list[Profile]:
    """One profile per (penalty, thinking) pair; ``thinking`` items are ``"off"``, ``"on"`` or
    ``"default"`` (send no reasoning switch)."""
    out = []
    for t in thinking:
        if t not in THINKING:
            raise ValueError(f"thinking must be one of {THINKING}, got {t!r}")
        for p in penalties:
            body = {**(sampling or {}), **penalty_fields(p, server)}
            if t != "default":
                body["chat_template_kwargs"] = {"enable_thinking": t == "on"}
            out.append(Profile(f"{p.replace('=', '')}_think-{t}", body, t == "on"))
    return out
