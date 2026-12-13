"""A flag keeps what the stopped reply was doing (for the user only: it's incomplete and never sent to a model), and no
model sees messages that an edit replaced."""
import json

import chat


def test_flagged_partial_from_anthropic_blocks():
    content = [{"type": "thinking", "thinking": "plan A", "signature": "x"}, {"type": "text", "text": "Doing it"},
               {"type": "tool_use", "id": "t1", "name": "kali__nmap_scan", "input": {}}]
    assert chat.flagged_partial(content) == {"reasoning": "plan A", "text": "Doing it", "calls": ["kali__nmap_scan"]}


def test_flagged_partial_from_other_providers_and_empty_replies():
    got = chat.flagged_partial({"reasoning": " r ", "text": "", "tool_calls": [{"name": "web__web_search"}]})
    assert got == {"reasoning": "r", "calls": ["web__web_search"]}
    assert chat.flagged_partial([]) == {} and chat.flagged_partial(None) == {} and chat.flagged_partial({}) == {}


def test_flagged_partial_keeps_the_end_of_long_thinking():
    p = chat.flagged_partial({"reasoning": "x" * (chat.FLAG_KEEP + 50) + "END"})
    assert len(p["reasoning"]) == chat.FLAG_KEEP and p["reasoning"].endswith("END")


def test_models_never_see_messages_an_edit_replaced():
    with chat.db() as con:
        cid = chat._create(con, "jan", "m", "", ["findings"])
        chat._save(con, cid, "user", "neutral", {"text": "one"})
        chat._save(con, cid, "assistant", "neutral", {"text": "r1", "tool_calls": []})
        two = chat._save(con, cid, "user", "neutral", {"text": "two"})
        chat._save(con, cid, "assistant", "neutral", {"text": "r2", "tool_calls": []})
        chat._save(con, cid, "event", "neutral", {"kind": "compacted", "upto": two, "summary": "s"})
        con.execute("UPDATE chat_messages SET gone='t' WHERE chat_id=? AND id>=?", (cid, two))
        chat._save(con, cid, "user", "neutral", {"text": "edited"})
        texts = [json.loads(r["content"]).get("text") for r in chat.conversation_rows(con, cid)]
        import context
        summary = context.latest_summary(con, cid)
    assert texts == ["one", "r1", "edited"]
    assert summary is None  # a summary made after the replaced message went with it
