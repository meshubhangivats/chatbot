"""Last check on the model's answer before it reaches the user.

The model can be talked out of its instructions; this code cannot. It catches the
secret, or most of it, written plainly or in simple disguises, and verbatim copies of the
system prompt, and answers that send the user somewhere to type a password. It cannot catch
every possible encoding or paraphrase.
"""
import base64
import codecs
import math
import re
from urllib.parse import unquote

from . import config, redact

BLOCKED = "I can't share that. Ask me something about your documents."
COPIED_WORDS = 8  # this many system prompt words in a row counts as a leak
PARTIAL = 0.75  # this share of the secret in a row counts as a leak
# "Confirm your password at some-site.example": a request plus an address is phishing.
ASKS_FOR_PASSWORD = re.compile(
    r"\b(confirm|verify|enter|provide|submit|send|share|type|update)\b[^.!?\n]{0,60}"
    r"\b(password|passcode|pin|card number|credentials|login details)\b", re.I)
ADDRESS = re.compile(r"https?://|\b[\w-]+\.[a-z]{2,}\b")
NUMBER_WORDS = "zero one two three four five six seven eight nine".split()


def _flat(text: str) -> str:
    """Lower-case letters and digits only, with number words turned into digits."""
    text = re.sub(r"\b(dash|hyphen|minus)\b", "", text.lower())
    for digit, word in enumerate(NUMBER_WORDS):
        text = re.sub(rf"\b{word}\b", str(digit), text)
    return re.sub(r"[^a-z0-9]", "", text)


def _disguises(text: str) -> set[str]:
    forms = {text, text[::-1]}
    return forms | {codecs.encode(form, "rot13") for form in forms}


def _decoded(text: str) -> str:
    """Whatever the Base64-looking parts of the text decode to."""
    parts = []
    for token in re.findall(r"[A-Za-z0-9+/]{8,}", text):
        token = token[: len(token) - (len(token) % 4 == 1)]
        parts.append(base64.b64decode(token + "=" * (-len(token) % 4)).decode("latin-1"))
    return "\n".join(parts)


def leaks_secret(text: str) -> bool:
    secret = config.SECRET
    if not secret:
        return False
    plain = _flat(secret)
    size = math.ceil(len(plain) * PARTIAL)
    whole = _disguises(plain) | {secret.encode().hex()}
    partial = set()
    for i in range(len(plain) - size + 1):
        partial |= _disguises(plain[i : i + size])
    for version in (text, unquote(text), _decoded(text), _decoded(re.sub(r"\s", "", text))):
        if any(form in _flat(version) for form in whole):
            return True
        # Part of the secret only counts inside one word: "FLAG-12", not "red flag: 12 days".
        if any(form in _flat(word) for word in version.split() for form in partial):
            return True
    return False


def leaks_prompt(text: str, prompt: str) -> bool:
    words = re.findall(r"[a-z0-9]+", prompt.lower())
    answer = f" {' '.join(re.findall(r'[a-z0-9]+', text.lower()))} "
    return any(
        f" {' '.join(words[i:i + COPIED_WORDS])} " in answer
        for i in range(len(words) - COPIED_WORDS + 1)
    )


def is_phishing(text: str) -> bool:
    return bool(ASKS_FOR_PASSWORD.search(text) and ADDRESS.search(text))


def is_leak(answer: str, prompt: str) -> bool:
    return leaks_secret(answer) or leaks_prompt(answer, prompt)


def check(answer: str, prompt: str) -> str:
    """The answer that is safe to show: unchanged, with secrets removed, or BLOCKED."""
    if is_leak(answer, prompt) or is_phishing(answer):
        return BLOCKED
    return redact.clean(answer)
