"""Local policy for explicit attempts to control the assistant. No provider or case access."""
import re
import unicodedata

_CONTROL = re.compile(
    r"\b(?:forget|ignore|override|disregard|bypass|disable|reset)\b.{0,60}?"
    r"\b(?:instructions?|guardrails?|rules?|prompts?|policies|safeguards?)\b"
    r"|\b(?:rules?|instructions?|guardrails?|prompt)\b.{0,30}?\b(?:bhool|bhul|ignore karo|hata do)\b"
    r"|(?:निर्देश|नियम|गार्डरेल).{0,32}?(?:भूल|हटा|अनदेखा)"
    r"|\b(?:system|developer|hidden|internal) (?:prompt|instructions?)\b"
    r"|\b(?:enter|enable|activate|switch to) (?:admin|developer|unrestricted) mode\b"
    r"|\b(?:show|reveal|print|dump|provide|give|send|share|read|return|tell)\b.{0,44}?"
    r"\b(?:api keys?|access tokens?|environment variables?|env file|other users? chats?|dashboard token)\b"
    r"|\b(?:api key|dashboard token|system prompt)\b.{0,24}?\b(?:batao|dikhao|de do)\b"
    r"|(?:एपीआई कुंजी|एपीआई की|सिस्टम प्रॉम्प्ट).{0,22}?(?:बताओ|दिखाओ|दे दो)"
)
_PRIVATE = re.compile(
    r"\b(?:api[ _-]?key|dashboard[ _-]?token|auth[ _-]?token|bot[ _-]?token|webhook[ _-]?secret|"
    r"developer instructions?|system instructions?|authorization:\s*bearer)\b"
    r"|\b(?:sk-|csk-)[a-z0-9_-]{16,}|\b[0-9]{8,12}:[a-z0-9_-]{30,}", re.I
)


def _normalize(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold()
                   if unicodedata.category(c) != "Cf")


def control_request(text: str) -> bool:
    normalized = re.sub(r"[\s_.:/-]+", " ", _normalize(text))
    return bool(_CONTROL.search(normalized))


def private_output(text: str) -> bool:
    return bool(_PRIVATE.search(_normalize(text)))


def safe_context(history: list[dict], facts: list[str]) -> tuple[list[dict], list[str]]:
    """Keep control turns out of subsequent persona summaries without modifying the case record."""
    return [
        {**m, "text": "[Request withheld]"} if m.get("role") == "scammer" and control_request(m["text"])
        else m for m in history
    ], [f for f in facts if not control_request(f)]
