import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from langchain_anthropic import ChatAnthropic
from langgraph.checkpoint.memory import InMemorySaver

from planner import chat, evaluate, graph, revision, writer

PLACE = {"place_id": "chester-township-pa", "name": "Chester Township"}


@pytest.mark.parametrize("question,answer,ok", list(evaluate.run()), ids=lambda v: v["ask"] if isinstance(v, dict) else "")
def test_demo_mode_answers(question, answer, ok):
    assert ok, answer


@pytest.fixture
def claude_stub(monkeypatch):
    """A stand-in for the Claude API that records requests and replays scripted replies."""
    requests, replies = [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            blocks, stop = replies.pop(0)
            message = {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-6", "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}
            if not requests[-1].get("stream"):
                body, kind = json.dumps({**message, "content": blocks, "stop_reason": stop}).encode(), "application/json"
            else:
                events = [{"type": "message_start", "message": {**message, "content": [], "stop_reason": None}}]
                for i, b in enumerate(blocks):
                    empty = {**b, "input": {}} if b["type"] == "tool_use" else {**b, "text": ""} if b["type"] == "text" else {**b, "signature": ""}
                    delta = {"type": "input_json_delta", "partial_json": json.dumps(b["input"])} if b["type"] == "tool_use" else {"type": "text_delta", "text": b["text"]} if b["type"] == "text" else {"type": "signature_delta", "signature": b["signature"]}
                    events += [{"type": "content_block_start", "index": i, "content_block": empty}, {"type": "content_block_delta", "index": i, "delta": delta}, {"type": "content_block_stop", "index": i}]
                events += [{"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 1}}, {"type": "message_stop"}]
                body, kind = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode(), "text/event-stream"
            self.send_response(200)
            self.send_header("content-type", kind)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setattr(writer, "ChatAnthropic", lambda **kw: ChatAnthropic(base_url=f"http://127.0.0.1:{server.server_port}", **kw))
    yield requests, replies
    server.shutdown()


def assert_valid_for_opus_5_6(request):
    assert request["model"] == "claude-opus-5-6" and request["thinking"] == {"type": "adaptive"} and request["output_config"]["effort"] == "medium"
    assert not {"temperature", "top_p", "top_k"} & set(request)
    assert request.get("tool_choice", {"type": "auto"})["type"] == "auto"


def test_claude_chat_runs_a_tool_and_keeps_history(ds, claude_stub):
    requests, replies = claude_stub
    report = graph.build(lambda _: ds, writer.TemplateWriter()).invoke({"place": PLACE})["report"]
    bot = chat.build(ds, report, InMemorySaver(), writer.chat_model(), original=report, change=None)
    replies += [([{"type": "tool_use", "id": "t1", "name": "what_if", "input": {"new_homes": 200, "homes_by_year": 2030}}], "tool_use"),
                ([{"type": "text", "text": "The forecast becomes 4,573."}], "end_turn"), ([], "refusal")]
    assert chat.answer_text(bot, "x", "What if 200 homes are built by 2030?") == "The forecast becomes 4,573."
    assert "4573" in json.dumps(requests[1]["messages"])
    assert chat.history(bot, "x")[-1] == {"role": "assistant", "text": "The forecast becomes 4,573."}
    assert "can't help" in chat.answer_text(bot, "x", "Something else")
    earlier = requests[1]["messages"]
    assert requests[2]["messages"][: len(earlier)] == earlier
    for r in requests:
        assert_valid_for_opus_5_6(r)


def test_claude_writer_asks_for_the_schema(claude_stub):
    requests, replies = claude_stub
    replies.append(([{"type": "text", "text": json.dumps({"headline": "h", "explanation": "e"})}], "end_turn"))
    replies.append(([{"type": "text", "text": '{"headline": "h'}], "schema_enforcement_failed"))
    w = writer.ClaudeWriter()
    assert w.sector({"title": "Roads"}, ["9"]) == {"headline": "h", "explanation": "e"}
    assert_valid_for_opus_5_6(requests[0])
    assert requests[0]["output_config"]["format"]["type"] == "json_schema"
    with pytest.raises(writer.WriterError):
        w.sector({"title": "Roads"}, [])


def test_claude_can_change_the_plan(ds, claude_stub):
    requests, replies = claude_stub
    report, saved, memory = graph.build(lambda _: ds, writer.TemplateWriter()).invoke({"place": PLACE})["report"], [], InMemorySaver()
    revise = graph.reviser(lambda _: ds, writer.TemplateWriter())

    def change(wanted):
        saved[:] = revision.add(saved, wanted, revision.original_projects(report))
        return revise(report, saved)
    title = "Replace ambulances as they wear out"
    thinking = {"type": "thinking", "thinking": "", "signature": "signed"}
    replies += [([thinking, {"type": "tool_use", "id": "t1", "name": "change_plan", "input": {"kind": "remove", "projects": [title], "reason": "Not ours"}}], "tool_use"),
                ([{"type": "text", "text": "Removed."}], "end_turn"), ([{"type": "text", "text": "Yes."}], "end_turn")]
    bot = chat.build(ds, report, memory, writer.chat_model(), original=report, change=change)
    assert list(chat.stream_answer(bot, "x", "Ambulances are not our job")) == [("status", "Updating the plan…"), ("token", "Removed.")]
    assert [c["key"] for c in saved] == ["ambulances"]
    assert "signed" in json.dumps(requests[1]["messages"]) and requests[0]["system"] == requests[1]["system"]
    # The next question has a new system prompt, so thinking from before it must not be sent again.
    bot = chat.build(ds, revise(report, saved), memory, writer.chat_model(), original=report, change=change)
    assert chat.answer_text(bot, "x", "Is it gone?") == "Yes."
    assert "signed" not in json.dumps(requests[2]["messages"]) and "Not ours" in json.dumps(requests[2]["system"])
    for r in requests:
        assert_valid_for_opus_5_6(r)
