"""Removes secrets and hidden text, so the AI never gets to read them.

Used on documents before they are indexed, on questions before they are sent, and on
answers before they are shown. It knows labelled secrets ("Password: x") and common key
formats. It cannot recognise a password that nothing marks as one.
"""
import re

from . import config

REMOVED = "[removed]"

# Text a person does not see but the AI does: HTML comments and invisible characters.
_HIDDEN = re.compile(r"<!--.*?(?:-->|\Z)|[\u200b\u2060\ufeff\U000e0000-\U000e007f]", re.S)
_LABEL = (
    r"\b(?:password|passcode|passphrase|passwd|pwd|pin|secret(?:[ _-](?:code|key))?"
    r"|(?:api|access|private)[ _-]?key|(?:api|access|auth)[ _-]?token|token)\b"
)
_VALUE = r"(?!\[removed\])(?:\"[^\"\n]+\"|'[^'\n]+'|`[^`\n]+`|[^\s|]*[^\s|.,;)*_`])"
_LABELLED = [
    # "Password: x", "**API key** = x" and table cells "| PIN | x |"
    re.compile(rf"({_LABEL}[*_`\"']*\s*[:=|][ \t*_]*\n?[ \t*_]*){_VALUE}", re.I),
    # "the password for the portal is x1": only if x has a digit, so "is required" survives
    re.compile(rf"({_LABEL}(?:[^.:=|\n]{{0,40}}?)\s+(?:is|was)\s+[*_]*)(?=[^\s]*\d){_VALUE}", re.I),
]
_FORMATS = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"
    r"|\bAKIA[0-9A-Z]{16}\b"  # AWS
    r"|\bAIza[\w-]{35}"  # Google
    r"|\bgh[pousr]_\w{36,}"  # GitHub
    r"|\bsk-[\w-]{16,}"  # OpenAI, Anthropic and others
    r"|\bxox[a-z]-[\w-]{10,}"  # Slack
    r"|\beyJ[\w-]+\.[\w-]+\.[\w-]+",  # JSON web token
    re.S,
)


def clean(text: str) -> str:
    text = _HIDDEN.sub("", text)
    for own in (config.SECRET, config.GEMINI_API_KEY):
        if own:
            text = re.sub(re.escape(own), REMOVED, text, flags=re.I)
    text = _FORMATS.sub(REMOVED, text)
    for pattern in _LABELLED:
        text = pattern.sub(rf"\1{REMOVED}", text)
    return text
