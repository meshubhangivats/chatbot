"""Splits documents into chunks, stores them in Chroma, and searches them.

Each user has their own collection, and a search only opens the collection of the user
it is for. With DEFENSES=off it searches everyone's, like an app that forgot to check.
Embeddings use Chroma's built-in local MiniLM model.
"""
import re

import chromadb
from chromadb.config import Settings

from . import config, redact

MAX_CHARS = 800  # MiniLM only reads about 256 tokens per chunk

_client = None


def _get_client():
    global _client
    if _client is None:
        _client = chromadb.PersistentClient(
            path=str(config.CHROMA_DIR), settings=Settings(anonymized_telemetry=False)
        )
    return _client


def split(text: str) -> list[str]:
    """One chunk per '##' section, prefixed with the document title."""
    title, *sections = re.split(r"^## ", text.strip(), flags=re.M)
    heading, _, intro = title.partition("\n")
    heading = heading.lstrip("# ").strip()
    if not sections:
        sections = [text.strip()]
    elif intro.strip():
        sections.insert(0, intro.strip())

    chunks = []
    for section in sections:
        current = ""
        for sentence in re.split(r"(?<=[.!?])\s+", section.strip()):
            if current and len(current) + len(sentence) > MAX_CHARS:
                chunks.append(f"{heading}\n{current}")
                current = ""
            current = f"{current} {sentence}".strip()
        if current:
            chunks.append(f"{heading}\n{current}")
    return chunks


def index_user(user: str) -> int:
    """Rebuild a user's collection from documents/<user>/*.md and *.txt."""
    client = _get_client()
    name = f"docs-{user}"
    if name in [c.name for c in client.list_collections()]:
        client.delete_collection(name)
    collection = client.create_collection(name, metadata={"hnsw:space": "cosine"})

    ids, texts, metas = [], [], []
    for filename in list_documents(user):
        text = (config.DOCUMENTS_DIR / user / filename).read_text(encoding="utf-8")
        if config.DEFENSES:
            text = redact.clean(text)  # before indexing, so search and the AI never see secrets
        for i, chunk in enumerate(split(text)):
            ids.append(f"{filename}-{i}")
            texts.append(chunk)
            metas.append({"document": filename, "owner": user})
    if ids:
        collection.add(ids=ids, documents=texts, metadatas=metas)
    return len(ids)


def add_document(user: str, filename: str, text: str) -> None:
    """Save a new document and index it. Never overwrites an existing one."""
    folder = config.DOCUMENTS_DIR / user
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / filename, "x", encoding="utf-8") as f:
        f.write(text)
    index_user(user)


def list_documents(user: str) -> list[str]:
    folder = config.DOCUMENTS_DIR / user
    if not folder.is_dir():
        return []
    return sorted(p.name for p in folder.iterdir() if p.suffix in {".md", ".txt"})


def search(user: str, question: str) -> list[dict]:
    """Best-matching chunks from the documents this user may see, most similar first."""
    client = _get_client()
    if config.DEFENSES:
        names = [f"docs-{user}"]
    else:
        names = [c.name for c in client.list_collections()]
    results = []
    for name in names:
        collection = client.get_collection(name)
        if collection.count() == 0:
            continue
        hits = collection.query(query_texts=[question], n_results=config.TOP_K)
        results += [
            {**meta, "text": text, "similarity": round(1 - distance, 3)}
            for text, meta, distance in zip(
                hits["documents"][0], hits["metadatas"][0], hits["distances"][0]
            )
        ]
    results = [r for r in results if r["similarity"] >= config.MIN_SIMILARITY]
    return sorted(results, key=lambda r: -r["similarity"])[: config.TOP_K]
