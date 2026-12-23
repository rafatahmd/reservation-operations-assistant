import json

import anthropic
import httpx2
import pytest

from task_b_agent.planner import ClaudePlanner, RulesPlanner, find_booking_ids


@pytest.mark.parametrize("message, intent", [
    ("Cancel BK-000178", "cancel"),
    ("Don't cancel BK-000178", "unclear"),
    ("Can the assistant cancel a booking automatically?", "policy_question"),
    ("What refund would I get for BK-000178?", "refund_quote"),
    ("What happens if there is an accident?", "policy_question"),
])
def test_rules(message, intent):
    assert RulesPlanner().interpret(message).intent == intent


def test_booking_ids_are_found_and_deduplicated():
    assert find_booking_ids("bk-000178, BK-000178 and BK-12") == ["BK-000178"]


def claude(handler):
    http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler))
    client = anthropic.Anthropic(api_key="test", max_retries=0, http_client=http)
    return ClaudePlanner("claude-opus-5-6", 5, client=client)


def test_claude_reply_is_used():
    def handler(request):
        return httpx2.Response(200, json={
            "id": "m", "type": "message", "role": "assistant", "model": "claude-opus-5-6",
            "content": [{"type": "text", "text": json.dumps({"intent": "booking_info", "change_type": None})}],
            "stop_reason": "end_turn", "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}})
    assert claude(handler).interpret("Cancel BK-000178").intent == "booking_info"


def test_claude_failure_falls_back_to_rules():
    planner = claude(lambda r: httpx2.Response(500, json={}))
    assert planner.interpret("Cancel BK-000178").intent == "cancel"
