"""In-process persona memory per case (one uvicorn worker): recent history, pinned key facts, stage.
Rebuilt from the store when missing (after a restart or an eviction), never silently reset (C-03).

Bounded: at most MAX_CASES cases (least recently used evicted first) and MAX_HISTORY messages per case (oldest
dropped; the first message lives on in the pinned key facts). The store stays the source of truth: a write to a
case that is not in memory is skipped, and the next get() rebuilds it from the store, which already holds it."""
from __future__ import annotations

import re
from collections import OrderedDict

from app.runtime import get_runtime

MAX_KEY_FACTS = 40
MAX_CASES = 1000
MAX_HISTORY = 400

# Labels used when intel becomes a pinned key fact.
FACT_LABELS = {
    "name": "Name they gave", "reference_code": "Code they gave", "organisation": "Organisation they claim",
    "employee_id": "Employee ID they gave", "amount": "Amount mentioned", "phone": "Phone they gave",
    "upi": "UPI ID they gave", "url": "Link they sent", "apk": "App file they sent",
    "bank_account": "Bank account they gave", "ifsc": "IFSC they gave", "email": "Email they gave",
    "card": "Card number they gave", "crypto_wallet": "Wallet they gave", "social_handle": "Handle they gave",
}

_CODE_RE = re.compile(r"\b[A-Za-z0-9-]{3,20}\b")
_NAME_RE = re.compile(r"\b(?:I am|I'm|my name is|this is)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})")
_ORG_RE = re.compile(r"\bfrom\s+([A-Z][A-Za-z&.]*(?:\s+[A-Z][A-Za-z&.]*){0,3})")


def fact_for(kind: str, value: str) -> str:
    return f"{FACT_LABELS.get(kind, kind)}: {value}"


def opening_facts(text: str) -> list[str]:
    """Codes and names from the first scammer message, so the persona can recall them later."""
    facts: list[str] = []
    for m in _CODE_RE.finditer(text or ""):
        code = m.group(0)
        # Codes look like GOLD77 or REF-1234: letters and digits together (pure numbers go through extraction).
        if any(c.isdigit() for c in code) and any(c.isalpha() for c in code):
            facts.append(f"Code they gave: {code}")
    for m in _NAME_RE.finditer(text or ""):
        facts.append(f"Name they gave: {m.group(1)}")
    for m in _ORG_RE.finditer(text or ""):
        facts.append(f"They said they are from: {m.group(1).rstrip('.')}")
    facts.append("Their first message: " + (text or "")[:200])
    return facts


class SessionMemory:
    """In-process memory per case: recent history, pinned key facts, stage. Rebuilt from the store if missing."""

    def __init__(self, max_cases: int = MAX_CASES, max_history: int = MAX_HISTORY) -> None:
        self.max_cases = max_cases
        self.max_history = max_history
        self._cases: OrderedDict[str, dict] = OrderedDict()

    def _new(self) -> dict:
        return {"history": [], "key_facts": [], "stage": "opening"}

    def __len__(self) -> int:
        return len(self._cases)

    def has(self, case_id: str) -> bool:
        return case_id in self._cases

    def _touch(self, case_id: str) -> None:
        self._cases.move_to_end(case_id)
        while len(self._cases) > self.max_cases:
            old, _ = self._cases.popitem(last=False)
            _forget_conversation(old)

    async def get(self, case_id: str) -> dict:
        mem = self._cases.get(case_id)
        if mem is not None:
            self._touch(case_id)
            return mem
        # Rebuild from the store; a store error propagates (fail loudly, never a silent reset).
        rows = await get_runtime().store.list_messages(case_id)
        mem = self._new()
        from app.models import MAX_TEXT_CHARS
        for r in rows[-self.max_history:]:  # the store keeps whole messages; the persona reads what it read live
            mem["history"].append({"role": r["role"], "text": r["text"][:MAX_TEXT_CHARS]})
        first = next((r["text"] for r in rows if r["role"] == "scammer"), None)
        if first:
            for f in opening_facts(first[:MAX_TEXT_CHARS]):
                self._add_fact(mem, f)
        try:
            store = get_runtime().store
            items = (await store.intel_for_cases([case_id]) if hasattr(store, "intel_for_cases")
                     else await store.list_intel(case_id))
            for item in items:
                if item.get("grounded", 1):  # never pin an unverified model suggestion as something they said
                    self._add_fact(mem, fact_for(item["kind"], item["value"]))
        except Exception:  # intel facts are a nice-to-have on rebuild
            pass
        if any(r["role"] == "persona" for r in rows):
            mem["stage"] = "engaged"
        # Another coroutine may have built it meanwhile; keep the first one.
        mem = self._cases.setdefault(case_id, mem)
        self._touch(case_id)
        return mem

    def append(self, case_id: str, role: str, text: str) -> None:
        """Add a message the caller has already persisted. Skipped when the case is not in memory: the next get()
        rebuilds it from the store, which already holds this message (no partial history, C-03)."""
        mem = self._cases.get(case_id)
        if mem is None:
            return
        mem["history"].append({"role": role, "text": text})
        del mem["history"][:-self.max_history]
        self._touch(case_id)

    @staticmethod
    def _add_fact(mem: dict, fact: str) -> None:
        fact = fact.strip()
        if not fact:
            return
        if fact.lower() in (f.lower() for f in mem["key_facts"]):
            return
        if len(mem["key_facts"]) < MAX_KEY_FACTS:
            mem["key_facts"].append(fact)

    def add_key_fact(self, case_id: str, fact: str) -> None:
        """Skipped when the case is not in memory; a rebuild re-derives facts from the store."""
        mem = self._cases.get(case_id)
        if mem is not None:
            self._add_fact(mem, fact)

    def forget_fact(self, case_id: str, fact: str) -> None:
        mem = self._cases.get(case_id)
        if mem and fact in mem["key_facts"]:
            mem["key_facts"].remove(fact)

    def set_stage(self, case_id: str, stage: str) -> None:
        mem = self._cases.get(case_id)
        if mem is not None:
            mem["stage"] = stage

    def forget(self, case_id: str) -> None:
        """Drop a case (for example when it closes); its conversation state goes with it."""
        self._cases.pop(case_id, None)
        _forget_conversation(case_id)


def _forget_conversation(case_id: str) -> None:
    from app.persona import conversation  # imported here: conversation imports FACT_LABELS from this module
    conversation.forget(case_id)


memory = SessionMemory()  # process-wide singleton (one uvicorn worker)
