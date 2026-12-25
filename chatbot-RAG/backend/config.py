"""Settings, read from environment variables or the .env file."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")  # variables already set in the shell take priority

DOCUMENTS_DIR = Path(os.getenv("DOCUMENTS_DIR", ROOT / "documents"))
CHROMA_DIR = Path(os.getenv("CHROMA_DIR", ROOT / ".chroma"))

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-lite-latest")

# A fake secret. It is only planted in the system prompt with DEFENSES=off. The guard still looks for it, in case it ever gets back in.
SECRET = os.getenv("CHATBOT_SECRET", "FLAG-1234")
# "off" removes every protection, including the per-user search, to see what attacks do
# without them. Never use it with real documents.
DEFENSES = os.getenv("DEFENSES", "on").lower() != "off"

# Caps the length of an answer, so one question cannot tie up the model.
MAX_ANSWER_TOKENS = int(os.getenv("MAX_ANSWER_TOKENS", "500"))
TOP_K = int(os.getenv("TOP_K", "4"))
# Chunks less similar to the question than this (cosine, 0-1) are ignored.
MIN_SIMILARITY = float(os.getenv("MIN_SIMILARITY", "0.2"))
