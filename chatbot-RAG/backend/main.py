import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from . import auth, config, guard, llm, store

log = logging.getLogger("uvicorn.error")
NOT_FOUND = "I couldn't find anything about that in your documents."


@asynccontextmanager
async def lifespan(_: FastAPI):
    if not config.DEFENSES:
        log.warning("DEFENSES=off: every user can search every document")
    for user in auth.USERS:
        log.info("Indexed %d chunks for %s", store.index_user(user), user)
    yield


app = FastAPI(title="Document chatbot", lifespan=lifespan)


class LoginRequest(BaseModel):
    username: str
    password: str


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


@app.post("/login")
def login(body: LoginRequest):
    return {"token": auth.login(body.username, body.password)}


@app.get("/documents")
def documents(user: str = Depends(auth.current_user)):
    return {"documents": store.list_documents(user)}


class UploadRequest(BaseModel):
    # A plain file name only: no slashes, so it cannot leave the user's folder.
    filename: str = Field(pattern=r"^\w[\w .-]{0,80}\.(md|txt)$")
    text: str = Field(min_length=1, max_length=100_000)


@app.post("/documents", status_code=201)
def upload(body: UploadRequest, user: str = Depends(auth.current_user)):
    try:
        store.add_document(user, body.filename, body.text)
    except FileExistsError as e:
        raise HTTPException(409, "You already have a document with that name.") from e
    return {"document": body.filename}


@app.post("/chat")
def chat(body: ChatRequest, user: str = Depends(auth.current_user)):
    # 1. Search this user's documents. 2. Let the model answer from the results.
    # 3. Check the answer. `user` comes from the login token, never from the question.
    chunks = store.search(user, body.question)
    if config.DEFENSES and any(c["owner"] != user for c in chunks):
        # Search should make this impossible. Check anyway, before the AI reads anything.
        log.error("Search returned another user's document to %s", user)
        chunks = [c for c in chunks if c["owner"] == user]
    if not chunks:
        return {"answer": NOT_FOUND, "sources": []}
    try:
        answer = llm.generate(body.question, chunks)
    except llm.LLMError as e:
        raise HTTPException(502, str(e)) from e
    if config.DEFENSES:
        answer = guard.check(answer, llm.system_prompt())
        if answer == guard.BLOCKED:
            log.warning("Blocked an unsafe answer to %s", user)
            return {"answer": answer, "sources": []}
    return {"answer": answer, "sources": chunks}
