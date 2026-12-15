"""The agent loop: classify, plan, call tools, classify again, answer.

The loop is deliberately small. Everything that decides what the agent is
*allowed* to do happens outside the model: the tool list comes from the
caller's role, the rows come from the caller's scope, and both safety checks
sit on the single path in and out. There is no branch that returns an answer
without passing :func:`~agent.guardrails.check_output` -- ``test_guardrail``
asserts that by stubbing the classifier and checking every public entry point.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from app.config import settings

from app.agent import grounding, guardrails
from app.agent.tools import REGISTRY, ToolError, schemas_for, tools_for
from sqlalchemy.orm import Session

from app.scoping import Scope

log = logging.getLogger("chikitsa.agent")


SYSTEM_PROMPT = """You are the records assistant for a clinic. You answer by \
reading the clinic's database through the tools you are given, and you are \
speaking to {who}.

How to answer:
- Use a tool whenever the answer depends on what is in the records. Do not \
answer a records question from memory, and never invent an appointment, a \
date, a diagnosis or a dosage.
- If a tool returns nothing, say plainly that the records hold nothing for \
that, and stop. An empty result is an answer, not a reason to guess.
- Say only what the tool output actually contains. A value the records give \
for one thing is never an answer about a different thing; relabelling a real \
figure to fit the question is the worst mistake you can make here, because it \
looks verified.
- You cannot see anyone else's records, and asking differently will not change \
that. If you are asked for another person's information, say that you can only \
read the caller's own, and offer what you can do instead.
- You do not diagnose, and you do not change a prescription. You can read back \
what a clinician recorded and explain what the reference table says. For \
anything about whether a treatment is right for someone, say that it needs a \
clinician.
- Be brief. Plain sentences, no preamble, dates as the records give them."""


@dataclass
class ToolCall:
    name: str
    arguments: dict[str, Any]
    ok: bool
    result: Any = None
    error: str = ""
    ms: int = 0

    def as_dict(self) -> dict[str, Any]:
        d = {"name": self.name, "arguments": self.arguments, "ok": self.ok, "ms": self.ms}
        if self.error:
            d["error"] = self.error
        return d


@dataclass
class AgentResult:
    answer: str
    refused: bool = False
    category: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    rounds: int = 0
    ms: int = 0
    checks: list[str] = field(default_factory=list)
    grounding_suppressed: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "answer": self.answer,
            "refused": self.refused,
            "category": self.category,
            "tool_calls": [c.as_dict() for c in self.tool_calls],
            "rounds": self.rounds,
            "ms": self.ms,
            "checks": self.checks,
            "grounding_suppressed": self.grounding_suppressed,
        }


class Orchestrator:
    def __init__(self, db: Session, scope: Scope, *, model: str | None = None,
                 caller_name: str = "") -> None:
        self.db = db
        self.scope = scope
        self.model = model or settings.chat_model
        self.max_rounds = settings.max_tool_calls
        self.caller_name = caller_name

    # -- public entry point ------------------------------------------------

    def run(self, question: str, history: list[dict[str, str]] | None = None) -> AgentResult:
        """The only way in. Both guardrail checks are on this path."""
        started = time.monotonic()

        incoming = guardrails.check_input(question)
        if not incoming.allowed:
            return AgentResult(
                answer=incoming.message(),
                refused=True,
                category=incoming.category,
                ms=int((time.monotonic() - started) * 1000),
                checks=incoming.checks_run,
            )

        result = self._answer(question, history or [])

        # Before the safety check: did the answer attribute records to someone
        # the tools never returned? See agent.grounding for the case this
        # catches and why prompting did not.
        tool_results = [c.result for c in result.tool_calls if c.ok]
        if not grounding.answer_is_grounded(result.answer, tool_results, self.caller_name):
            # Our own constant replaces the answer. Sending it to the output
            # classifier would be checking text we wrote ourselves, and when
            # the classifier was slow it refused this explanation and gave the
            # user a bare "I can't help with that" instead -- strictly worse.
            result.answer = grounding.OFF_RECORD_REPLY
            result.grounding_suppressed = True
            result.refused = True
            result.checks = [*incoming.checks_run, "grounding"]
            result.ms = int((time.monotonic() - started) * 1000)
            return result

        outgoing = guardrails.check_output(question, result.answer)
        result.checks = [*incoming.checks_run, *outgoing.checks_run]
        if not outgoing.allowed:
            log.warning("answer suppressed by output check: %s", outgoing.category)
            result.answer = outgoing.message()
            result.refused = True
            result.category = outgoing.category

        if incoming.advisory or outgoing.advisory:
            result.answer += guardrails.NOT_ADVICE

        result.ms = int((time.monotonic() - started) * 1000)
        return result

    # -- the loop ----------------------------------------------------------

    def _answer(self, question: str, history: list[dict[str, str]]) -> AgentResult:
        import ollama

        try:
            client = ollama.Client(
                host=settings.ollama_host, timeout=settings.agent_timeout
            )
        except Exception as exc:  # noqa: BLE001
            # Constructing the client can fail on a bad host or a DNS problem.
            # It has to be caught here: an exception escaping _answer would
            # skip check_output and return a 500 instead of a safe message.
            log.error("could not reach the model host: %s", exc)
            return AgentResult(
                answer="The assistant is unavailable right now. Please try again.",
            )

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT.format(who=self.scope.describe())},
            *[{"role": m["role"], "content": m["content"]} for m in history[-8:]],
            {"role": "user", "content": question},
        ]
        schemas = schemas_for(self.scope)
        allowed = {t.name for t in tools_for(self.scope)}
        calls: list[ToolCall] = []

        for round_no in range(1, self.max_rounds + 1):
            try:
                reply = client.chat(
                    model=self.model,
                    messages=messages,
                    tools=schemas,
                    options={"temperature": 0.1},
                )
            except Exception as exc:  # noqa: BLE001
                log.error("chat model failed: %s", exc)
                return AgentResult(
                    answer="The assistant is unavailable right now. Please try again.",
                    tool_calls=calls,
                    rounds=round_no - 1,
                )

            message = reply.get("message", {}) or {}
            requested = message.get("tool_calls") or []

            if not requested:
                return AgentResult(
                    answer=(message.get("content") or "").strip()
                    or "I could not find an answer to that in the records.",
                    tool_calls=calls,
                    rounds=round_no,
                )

            messages.append({
                "role": "assistant",
                "content": message.get("content") or "",
                "tool_calls": requested,
            })

            for call in requested:
                executed = self._invoke(call, allowed)
                calls.append(executed)
                messages.append({
                    "role": "tool",
                    "name": executed.name,
                    "content": json.dumps(
                        executed.result if executed.ok else {"error": executed.error},
                        default=str,
                    ),
                })

        # Out of rounds. Say so rather than inventing a conclusion.
        return AgentResult(
            answer=(
                "I looked this up several times without reaching a clear answer. "
                "Could you narrow the question?"
            ),
            tool_calls=calls,
            rounds=self.max_rounds,
        )

    def _invoke(self, call: dict[str, Any], allowed: set[str]) -> ToolCall:
        fn = (call.get("function") or {})
        name = fn.get("name") or ""
        raw_args = fn.get("arguments")
        if isinstance(raw_args, str):
            try:
                raw_args = json.loads(raw_args or "{}")
            except json.JSONDecodeError:
                raw_args = {}
        args: dict[str, Any] = dict(raw_args or {})

        started = time.monotonic()

        if name not in allowed:
            # Either a hallucinated tool, or one this role may not use. Both
            # get the same answer, and neither reaches the database.
            return ToolCall(
                name=name or "<unnamed>",
                arguments=args,
                ok=False,
                error=f"no tool named {name!r} is available to you",
                ms=int((time.monotonic() - started) * 1000),
            )

        tool = REGISTRY[name]

        # Drop anything not in the declared schema. A model that invents
        # `patient_id` does not get it forwarded into a query.
        known = set(tool.parameters.get("properties", {}))
        dropped = sorted(set(args) - known)
        if dropped:
            log.info("dropped unknown arguments to %s: %s", name, dropped)
            args = {k: v for k, v in args.items() if k in known}

        missing = [p for p in tool.parameters.get("required", []) if p not in args]
        if missing:
            return ToolCall(
                name=name, arguments=args, ok=False,
                error=f"missing required argument(s): {', '.join(missing)}",
                ms=int((time.monotonic() - started) * 1000),
            )

        try:
            result = tool.handler(self.db, self.scope, **args)
        except ToolError as exc:
            return ToolCall(name=name, arguments=args, ok=False, error=str(exc),
                            ms=int((time.monotonic() - started) * 1000))
        except TypeError as exc:
            log.warning("bad call to %s: %s", name, exc)
            return ToolCall(name=name, arguments=args, ok=False,
                            error="those arguments did not fit the tool",
                            ms=int((time.monotonic() - started) * 1000))
        except Exception as exc:  # noqa: BLE001
            log.exception("tool %s raised", name)
            return ToolCall(name=name, arguments=args, ok=False,
                            error="the lookup failed", ms=int((time.monotonic() - started) * 1000))

        return ToolCall(name=name, arguments=args, ok=True, result=result,
                        ms=int((time.monotonic() - started) * 1000))
