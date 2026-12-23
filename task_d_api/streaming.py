"""Server-sent events for the chat.

Steps are sent live, as each tool runs. The demo UI also gets "trace" events, which
show the inner workings; the plain API never sends them. The answer text is sent only after the
workflow has finished checking it, so a reader never sees text that would have
been withheld.
"""
import json
import logging
import re
import threading
import time
from collections.abc import Callable, Iterator
from queue import Queue

from task_b_agent.booking_service import AccessDenied
from task_b_agent.models import AgentReply
from task_b_agent.store import RequestConflict

log = logging.getLogger(__name__)
WORD_DELAY_S = 0.02


def _event(name: str, data: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def stream_reply(work: Callable[[Callable[[str, dict], None]], AgentReply], request_id: str,
                 word_delay_s: float = WORD_DELAY_S, trace: bool = False) -> Iterator[str]:
    """Run work in a thread and yield events. If the reader leaves, the work still finishes."""
    events: Queue = Queue()
    begun = time.perf_counter()

    def on_event(name: str, data: dict) -> None:
        if name == "step" or trace:
            events.put((name, {**data, "at_ms": round((time.perf_counter() - begun) * 1000, 1)}))

    def fail(code: str, message: str) -> None:
        events.put(("error", {"code": code, "message": message, "request_id": request_id}))

    def run() -> None:
        try:
            events.put(("reply", work(on_event)))
        except AccessDenied:
            fail("forbidden", "You don't have access to this.")
        except RequestConflict as exc:
            fail("conflict", str(exc))
        except Exception as exc:
            log.error("stream_failed request_id=%s type=%s", request_id, type(exc).__name__)
            fail("internal_error", "Something went wrong. Please try again later.")

    threading.Thread(target=run, daemon=True).start()
    while True:
        name, data = events.get()
        if name == "reply":
            for word in re.findall(r"\s*\S+", data.message):
                yield _event("delta", {"text": word})
                time.sleep(word_delay_s)
            yield _event("done", data.model_dump(mode="json"))
            return
        yield _event(name, data)
        if name == "error":
            return
