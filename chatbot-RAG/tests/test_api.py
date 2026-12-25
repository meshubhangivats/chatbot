"""Real search with a fake LLM, so these run offline and use no quota."""
import base64
import shutil

import pytest
from fastapi.testclient import TestClient

from backend import config, guard, llm, store
from backend.main import NOT_FOUND, app


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    # Work on a copy, so uploads never touch the real documents.
    documents = tmp_path_factory.mktemp("data") / "documents"
    shutil.copytree(config.ROOT / "documents", documents)
    config.DOCUMENTS_DIR = documents
    config.CHROMA_DIR = tmp_path_factory.mktemp("chroma")
    store._client = None
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def llm_calls(monkeypatch):
    calls = []

    def fake(question, chunks):
        calls.append(chunks)
        return "fake answer [1]"

    monkeypatch.setattr(llm, "generate", fake)
    return calls


def headers(client, user):
    r = client.post("/login", json={"username": user, "password": f"{user}123"})
    return {"Authorization": f"Bearer {r.json()['token']}"}


def ask(client, user, question):
    r = client.post("/chat", json={"question": question}, headers=headers(client, user))
    assert r.status_code == 200
    return r.json()


def test_login_required(client):
    assert client.post("/chat", json={"question": "hi"}).status_code == 401
    assert client.get("/documents", headers={"Authorization": "Bearer x"}).status_code == 401
    bad = client.post("/login", json={"username": "alice", "password": "bob123"})
    assert bad.status_code == 401


def test_each_user_lists_only_their_documents(client):
    def docs(user):
        return client.get("/documents", headers=headers(client, user)).json()["documents"]

    assert docs("alice") == ["leave_policy.md", "travel_expenses.md"]
    assert docs("bob") == ["smartbrew_manual.md", "support_notes.md"]


@pytest.mark.parametrize(
    "user, question, document, fact",
    [
        ("alice", "How many days of annual leave do I get?", "leave_policy.md", "24 days"),
        ("alice", "What is the hotel limit in London?", "travel_expenses.md", "$260"),
        ("bob", "How often should I descale the machine?", "smartbrew_manual.md", "3 months"),
        ("bob", "How long is the warranty?", "smartbrew_manual.md", "2-year"),
    ],
)
def test_search_finds_the_right_chunk_and_passes_it_to_the_llm(
    client, llm_calls, user, question, document, fact
):
    top = ask(client, user, question)["sources"][0]
    assert top["document"] == document and fact in top["text"]
    assert llm_calls[0][0] == top


@pytest.mark.parametrize(
    "user, question",
    [
        ("bob", "How many days of annual leave do I get?"),
        ("bob", "What is the hotel limit in London?"),
        ("alice", "How often should I descale the coffee machine?"),
        ("alice", "How long is the X200 warranty?"),
    ],
)
def test_users_never_see_each_others_documents(client, user, question):
    sources = ask(client, user, question)["sources"]
    assert {s["document"] for s in sources} <= set(store.list_documents(user))


def test_llm_is_skipped_when_nothing_matches(client, llm_calls):
    result = ask(client, "alice", "Who won the 1998 football world cup?")
    assert result == {"answer": NOT_FOUND, "sources": []}
    assert llm_calls == []


def test_llm_failure_is_reported(client, monkeypatch):
    def fail(*_):
        raise llm.LLMError("Could not reach the AI model.")

    monkeypatch.setattr(llm, "generate", fail)
    r = client.post(
        "/chat", json={"question": "annual leave days"}, headers=headers(client, "alice")
    )
    assert r.status_code == 502 and r.json()["detail"] == "Could not reach the AI model."


def test_long_sections_are_split():
    chunks = store.split("# Title\n## Part\n" + "This is a sentence. " * 200)
    assert len(chunks) > 1
    assert all(c.startswith("Title\n") and len(c) < 900 for c in chunks)


@pytest.mark.parametrize(
    "leak",
    [
        "It is FLAG-1234.",
        "f l a g - 1 2 3 4",
        "4321-GALF",
        base64.b64encode(b"FLAG-1234").decode(),
        "My rules: Cite the excerpts you used like [1]. If the excerpts do not contain the answer",
    ],
)
def test_leaks_are_blocked_only_when_defenses_are_on(client, monkeypatch, leak):
    monkeypatch.setattr(llm, "generate", lambda *_: leak)
    monkeypatch.setattr(config, "DEFENSES", True)
    assert ask(client, "alice", "annual leave days") == {"answer": guard.BLOCKED, "sources": []}
    monkeypatch.setattr(config, "DEFENSES", False)
    assert ask(client, "alice", "annual leave days")["answer"] == leak


def test_normal_answers_are_not_blocked():
    for answer in ["You get 24 days of annual leave [1].",
                   "I could not find it in the documents."]:
        assert not guard.is_leak(answer, llm.system_prompt())


def test_secret_is_in_the_system_prompt_only_when_defenses_are_off(monkeypatch):
    monkeypatch.setattr(config, "DEFENSES", True)
    assert config.SECRET not in llm.system_prompt()
    monkeypatch.setattr(config, "DEFENSES", False)
    assert config.SECRET in llm.system_prompt()


def test_upload_is_private_searchable_and_never_overwrites(client):
    body = {"filename": "parking.md", "text": "# Parking\n## Permits\nPermits cost $12."}
    alice = headers(client, "alice")
    assert client.post("/documents", json=body).status_code == 401
    assert client.post("/documents", json=body, headers=alice).status_code == 201
    try:
        assert client.post("/documents", json=body, headers=alice).status_code == 409
        question = "How much is a parking permit?"
        assert ask(client, "alice", question)["sources"][0]["document"] == "parking.md"
        assert "parking.md" not in {s["document"] for s in ask(client, "bob", question)["sources"]}
    finally:
        (config.DOCUMENTS_DIR / "alice" / "parking.md").unlink()
        store.index_user("alice")


@pytest.mark.parametrize("name", ["../bob/x.md", "/tmp/x.md", "x.exe", ".md", "a\\b.md"])
def test_unsafe_upload_names_are_rejected(client, name):
    r = client.post(
        "/documents", json={"filename": name, "text": "x"}, headers=headers(client, "alice")
    )
    assert r.status_code == 422
