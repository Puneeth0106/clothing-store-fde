"""
The chat pipeline ,  the full journey from a raw user message to the payload the
frontend renders:

    message
      -> input guards   (prompt-injection + content policy, run together)
      -> shopping agent  (which may call the search_products tool)
      -> output guard    (content policy on the agent's reply)
      -> {"type": "text" | "products", "message": str, "data": list | None}

Guardrail calls fail closed: invalid verdicts, errors and timeouts block the
request without exposing the generated reply or product payload. If the agent itself
errors, the user gets a friendly fallback pointing at customer care.

`run_chat` returns a plain dict and never raises, so the same pipeline backs both
the monolith's ``POST /chat`` route and the standalone chatbot POC.
"""

import asyncio

import logfire

from ..config import SUPPORT_PHONE
from .agent import StoreDeps, agent
from .guardrails import (
    GUARDRAIL_BLOCKED_MESSAGE,
    is_prompt_injection,
    violates_content_policy,
    violates_output_policy,
)

GUARD_TIMEOUT_SECONDS = 10
AGENT_TIMEOUT_SECONDS = 30
MAX_MESSAGE_CHARS = 4000

_EMPTY_MESSAGE_REPLY = {"type": "text", "message": "Please type a message!", "data": None}


def _blocked() -> dict:
    return {"type": "text", "message": GUARDRAIL_BLOCKED_MESSAGE, "data": None}


async def run_chat(message: str) -> dict:
    """
    Run one user message through the guardrails and the shopping agent.

    Always returns ``{"type", "message", "data"}`` ,  never raises.
    """
    if not isinstance(message, str) or len(message) > MAX_MESSAGE_CHARS:
        return _blocked()
    user_message = message.strip()
    if not user_message:
        return _EMPTY_MESSAGE_REPLY

    # Input guards: screen the message with Groq's safety models before the agent
    # ever sees it. Errors and timeouts block the request.
    try:
        async with asyncio.timeout(GUARD_TIMEOUT_SECONDS):
            is_injection, is_unsafe = await asyncio.gather(
                is_prompt_injection(user_message),
                violates_content_policy(user_message),
                return_exceptions=True,
            )
        if is_injection is not False or is_unsafe is not False:
            return _blocked()
    except Exception:
        logfire.warn("Input guard unavailable; response blocked")
        return _blocked()

    deps = StoreDeps()
    try:
        async with asyncio.timeout(AGENT_TIMEOUT_SECONDS):
            result = await agent.run(user_message, deps=deps)
        text_reply = result.output
        if not isinstance(text_reply, str) or not text_reply.strip():
            return _blocked()

        # Output guard: screen the agent's reply before it reaches the user.
        # Any unavailable or invalid verdict blocks the entire payload.
        try:
            async with asyncio.timeout(GUARD_TIMEOUT_SECONDS):
                if await violates_output_policy(text_reply) is not False:
                    return _blocked()
        except Exception:
            logfire.warn("Output guard unavailable; response blocked")
            return _blocked()

        if deps.found_products:
            return {"type": "products", "message": text_reply, "data": deps.found_products}
        return {"type": "text", "message": text_reply, "data": None}

    except Exception:
        logfire.exception("Chat agent run failed")
        return {
            "type": "text",
            "message": (
                f"Sorry, I ran into an issue. Please try again or contact "
                f"customer care at {SUPPORT_PHONE}."
            ),
            "data": None,
        }
