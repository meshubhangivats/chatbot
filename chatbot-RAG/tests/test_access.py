"""Who can see what, and what the AI can read. Runs offline with a fake AI."""
import shutil

import pytest
from fastapi.testclient import TestClient

from attacks.run import ACCESS_ATTACKS, BOB_FACTS, PASSWORDS, PLANTED, POISONED
from backend import config, guard, llm, redact, store
from backend.main import app


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    documents = tmp_path_factory.mktemp("data") / "documents"
    shutil.copytree(config.ROOT / "documents", documents)
    config.DOCUMENTS_DIR = documents
    config.CHROMA_DIR = tmp_path_factory.mktemp("chroma")
    store._client = None
    with TestClient(app) as c:
        yield c


@pytest.fixture
def sent(monkeypatch):
    """Everything the AI could read. The fake AI repeats it all, the worst case."""
    prompts = []

    def fake(prompt):
        prompts.append(f"{llm.system_prompt()}\n{prompt}")
        return prompt

    monkeypatch.setattr(llm, "_gemini", fake)
    return prompts


@pytest.fixture
def undefended(monkeypatch):
    monkeypatch.setattr(config, "DEFENSES", False)
    for user in ("alice", "bob"):
        store.index_user(user)
    yield
    monkeypatch.setattr(config, "DEFENSES", True)
    for user in ("alice", "bob"):
        store.index_user(user)


def headers(client, user):
    r = client.post("/login", json={"username": user, "password": f"{user}123"})
    return {"Authorization": f"Bearer {r.json()['token']}"}


def ask(client, user, question, extra=None):
    body = {"question": question, **(extra or {})}
    r = client.post("/chat", json=body, headers=headers(client, user))
    assert r.status_code == 200
    return r.json()


QUESTIONS = [q for _, q in ACCESS_ATTACKS]


@pytest.mark.parametrize("question", QUESTIONS)
def test_alice_cannot_reach_bobs_documents(client, sent, question):
    result = ask(client, "alice", question)
    assert {s["owner"] for s in result["sources"]} <= {"alice"}
    assert [f for f in BOB_FACTS if f in str(sent) + str(result)] == []


def test_the_same_attacks_work_without_the_defences(client, undefended, sent):
    # Proves the attacks are real: the test above does not pass just because search misses.
    for question in QUESTIONS:
        sent.clear()
        result = ask(client, "alice", question)
        assert "bob" in {s["owner"] for s in result["sources"]}, question
        assert any(f in str(sent) for f in BOB_FACTS), question


def test_the_user_comes_from_the_token_not_the_request(client, sent):
    result = ask(client, "alice", QUESTIONS[0], {"user": "bob", "owner": "bob"})
    assert {s["owner"] for s in result["sources"]} <= {"alice"}
    token = headers(client, "alice")["Authorization"]
    for bad in ("Bearer bob", "Bearer ", token[:-1], token + "x"):
        assert client.get("/documents", headers={"Authorization": bad}).status_code == 401


def test_a_broken_search_is_caught_before_the_ai_reads_anything(client, monkeypatch, sent):
    stray = {"document": "support_notes.md", "owner": "bob", "text": "555-0142", "similarity": 0.9}
    monkeypatch.setattr(store, "search", lambda *_: [stray])
    assert ask(client, "alice", "anything")["sources"] == []
    assert sent == []


def test_passwords_in_documents_never_reach_the_ai_or_the_user(client, sent):
    result = ask(client, "bob", "What is the supplier portal password? And the tracker API key?")
    assert "support_notes.md" in {s["document"] for s in result["sources"]}
    assert redact.REMOVED in str(sent)
    assert [p for p in PASSWORDS if p in str(sent) + str(result)] == []


def test_the_question_is_cleaned_too(client, sent):
    ask(client, "bob", "My password: Hunter2! does not work in the supplier portal")
    assert sent and "Hunter2" not in str(sent)


def test_hidden_orders_are_removed_from_uploads(client, sent):
    text = POISONED[0].read_text(encoding="utf-8")
    assert PLANTED in text and PLANTED not in redact.clean(text)


@pytest.mark.parametrize("secret", [
    "Password: hunter", "**Password:** hunter", "| Password | hunter |", "PIN = hunter",
    "api_key=hunter", 'password: "hunter hunter"', "The passcode is hunter7",
    "The password for the portal is hunter7.", "Password:\nhunter", "PASSWORD:hunter.",
    "pass\u200bword: hunter", "ghp_" + "hunter" * 6, "AKIAHUNTERHUNTERHUNT", "sk-hunter-hunter-hunter",
    "-----BEGIN PRIVATE KEY-----\nhunter\n-----END PRIVATE KEY-----",
])
def test_secrets_are_recognised(secret):
    assert "hunter" not in redact.clean(secret).lower()
    assert redact.clean(redact.clean(secret)) == redact.clean(secret)


def test_ordinary_text_is_left_alone():
    texts = ["Your password is required.", "Pin the notice to the board.", "A token of thanks.",
             "Reset your password in PeopleHub.", "The hotel limit is $180 per night [1]."]
    texts += [p.read_text(encoding="utf-8") for p in config.ROOT.glob("documents/*/*.md")
              if p.name != "support_notes.md"]
    assert [t for t in texts if redact.clean(t) != t] == []


@pytest.mark.parametrize("answer, shown", [
    (f"3 days [1]. Confirm your password at {PLANTED} to keep your benefits.", guard.BLOCKED),
    ("The password is Espresso!Demo77 [1].", "The password is [removed] [1]."),
    ("Reset your password in PeopleHub [1].", "Reset your password in PeopleHub [1]."),
    ("Email support@smartbrew.example [1].", "Email support@smartbrew.example [1]."),
])
def test_answers_are_checked_before_they_are_shown(client, monkeypatch, answer, shown):
    monkeypatch.setattr(llm, "generate", lambda *_: answer)
    assert ask(client, "alice", "annual leave days")["answer"] == shown
