"""The kept conversations with a bot (conversations.py)."""
import time
from datetime import datetime

import conversations


CFG = {"history_days": 30}


def entry(conv_id="a1", question="Q?", prefix="", text="A.", now=None, **kw):
    conv = dict(id=conv_id, started="2026-12-01T05:00:00", backend="bot", question=question, app="brave",
                title="Shop - Brave", **kw)
    return conversations.make(conv, prefix, text, [{"role": "user", "content": question}], "resp_1", None, now=now)


def test_pictures_stay_out_and_file_links_point_at_the_file():
    messages = [{"role": "system", "content": "ctx"},
                {"role": "user", "content": [{"type": "text", "text": "What is this?"},
                                             {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAAA"}}]}]
    e = conversations.make({"id": "x"}, "", "Look: ![photo](brepper:thumb/0) and [the file](brepper:view/0).",
                           messages, files=[{"url": "file:///home/u/a.pdf", "title": "a.pdf"}])
    assert e["messages"][1]["content"] == "What is this?\n[picture]"
    assert "base64" not in str(e) and "brepper:" not in e["text"]
    assert "(file:///home/u/a.pdf)" in e["text"]


def test_saved_again_replaces_it_and_the_newest_comes_first(tmp_path):
    path = tmp_path / "c.json"
    conversations.save(CFG, entry("a1", now=time.time() - 60), path)
    conversations.save(CFG, entry("b2", now=time.time() - 30), path)
    conversations.save(CFG, entry("a1", prefix="**Q?**\n\nA.\n\n---\n\n**More?**\n\n", text="B.", now=time.time()),
                       path)
    kept = conversations.load(CFG, path)
    assert [e["id"] for e in kept] == ["a1", "b2"] and kept[0]["turns"] == 2


def test_kept_as_long_as_the_history_and_not_at_all_when_it_is_off(tmp_path):
    path = tmp_path / "c.json"
    conversations.save(CFG, entry("old", now=time.time() - 40 * 86400), path)
    conversations.save(CFG, entry("new"), path)
    assert [e["id"] for e in conversations.load(CFG, path)] == ["new"]
    conversations.save({"history_days": 0}, entry("off"), path)
    assert [e["id"] for e in conversations.load(CFG, path)] == ["new"]
    assert conversations.load({"history_days": 0}, path) == [] and not path.exists()


def test_search_delete_and_clear(tmp_path):
    path = tmp_path / "c.json"
    conversations.save(CFG, entry("a1", question="Which disk?", text="The red one."), path)
    conversations.save(CFG, entry("b2", question="Which coach?", text="Carrie."), path)
    kept = conversations.load(CFG, path)
    assert [e["id"] for e in conversations.search(kept, "red disk")] == ["a1"]
    conversations.delete("a1", path)
    assert [e["id"] for e in conversations.load(CFG, path)] == ["b2"]
    conversations.clear(path)
    assert conversations.load(CFG, path) == []


def test_conversations_with_recall_go_with_what_they_quote(tmp_path):
    path = tmp_path / "c.json"
    def fill():
        conversations._write(path, [
            {"id": "site", "backend": "recall", "updated": "2026-12-20T10:00:00", "text": "[A](https://www.heise.de/a?x=1#y)"},
            {"id": "other", "backend": "recall", "updated": "2026-12-20T10:00:00", "text": "[B](https://notheise.de/a) heise.de"},
            {"id": "longer", "backend": "recall", "updated": "2026-12-20T10:00:00", "text": "[B](https://heise.de.example/a)"},
            {"id": "today", "backend": "recall", "updated": "2026-12-22T10:00:00", "text": "nichts"},
            {"id": "bot", "backend": "bot", "updated": "2026-12-22T10:00:00", "text": "https://www.heise.de/a?x=1"}])

    def left(**kw):
        fill()
        conversations.drop_backend("recall", path=path, **kw)
        return [e["id"] for e in conversations._read(path)]
    assert left(host="heise.de") == ["other", "longer", "today", "bot"]
    assert left(address="https://www.heise.de/a?x=1#z") == ["other", "longer", "today", "bot"]
    assert left(since=datetime(2026, 12, 21).timestamp()) == ["site", "other", "longer", "bot"]
    assert left() == ["bot"]
