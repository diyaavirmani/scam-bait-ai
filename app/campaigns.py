"""Content-similarity campaign groups over processed calls (a lead for investigation, never proof of a link).

A group gathers cases whose inbound text (messages.role = "scammer": the caller or sender side) is nearly the same
once the parts that change from one recipient to the next are removed. Typical members are one robocall or
broadcast announcement received many times. Local and transparent: no model calls, no external vector store.

Text: the case's inbound messages (MAX_CASE_CHARS), lower-cased; URLs, e-mail and UPI handles, amounts, phone
numbers and other digit runs become placeholders (<url>, <email>, <upi>, <amount>, <phone>, <num>, <id>).
Features: word 1-2 grams and character 4-grams, weighted TF-IDF (1 + log tf, smoothed idf over the documents
compared in this call) and L2-normalised. Score against a group: 0.5 * word cosine + 0.5 * character cosine with
the group centroid (mean of its newest MAX_MEMBERS member vectors), over the MAX_CAMPAIGNS most recently updated
groups.

A case joins the best group when its score is at least JOIN_THRESHOLD. Otherwise it starts a new one-member group
only when it looks automated or commercial (interaction_type automated or mixed, an automated automation_kind, a
promotional or transactional intent) or has a one-way broadcast shape (at most BROADCAST_MAX_MESSAGES inbound
messages and BROADCAST_MIN_WORDS words). A case classified human never starts a group. Each membership stores the
score and its reasons (the score, the threshold, the shared phrases, why the case was eligible).

Never: network links (app/networks.py), fraud labels or any change to the case. Similar content is a lead only.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import secrets
import weakref
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any, Optional

from app.models import MAX_TEXT_CHARS, Event, utc_now

log = logging.getLogger("scambait.campaigns")

JOIN_THRESHOLD = 0.5  # scripts/campaign_similarity_table.py: variants of one text 0.61-1.00, different texts <= 0.17
MAX_CASE_CHARS = MAX_TEXT_CHARS
MAX_CASE_MESSAGES = 20
MIN_TOKENS = 8
MAX_CAMPAIGNS = 100
MAX_MEMBERS = 3
BROADCAST_MAX_MESSAGES = 3
BROADCAST_MIN_WORDS = 25
TOP_SHARED = 8
MAX_DETAIL_MEMBERS = 500
AUTOMATED_KINDS = ("prerecorded", "ivr", "marketing", "transactional")
COMMERCIAL_INTENTS = ("promotional", "transactional")
CAMPAIGN_ID_RE = re.compile(r"^cg_[0-9a-f]{12}$")
LEAD_NOTE = ("Grouped by similar content only: a lead for review, not proof that the cases come from the same "
             "sender, and never used for scammer networks or fraud decisions.")

_URL_RE = re.compile(r"(?:https?://|www\.)\S{1,300}")
_EMAIL_RE = re.compile(r"\b[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,4}")
_UPI_RE = re.compile(r"\b[\w.-]{2,64}@[a-z]{2,32}\b")
_AMOUNT_RE = re.compile(r"(?:\u20b9|\brs\b\.?|\binr\b)\s?\d[\d,.]{0,15}"
                        r"|\b\d[\d,.]{0,15}\s?(?:lakhs?|lacs?|crores?|cr|k|rupees|rs)\b")
_PHONE_RE = re.compile(r"\+?\d[\d -]{8,14}\d")
_TOKEN_RE = re.compile(r"[\w\u0900-\u0963\u0966-\u097f]+")
_SENTINELS = {"qqurlqq": "<url>", "qqemailqq": "<email>", "qqupiqq": "<upi>", "qqamountqq": "<amount>",
              "qqphoneqq": "<phone>"}
_DISPLAY_STOP = frozenset({
    "a", "an", "the", "to", "of", "and", "or", "for", "in", "on", "at", "is", "are", "be", "you", "your", "this",
    "that", "with", "from", "by", "it", "we", "our", "has", "have", "will", "can", "now", "just", "ke", "ki", "ka",
    "ko", "se", "hai", "hain", "aap", "aapke", "aapka", "aapki", "liye", "par", "mein", "me", "yeh", "ye", "kripya",
    "please"})

_locks: "weakref.WeakKeyDictionary[Any, asyncio.Lock]" = weakref.WeakKeyDictionary()

# Keep historical mixed groups intact on disk but out of comparisons and results. Their labels and
# similarity scores were derived from both populations, so filtering individual members is insufficient.
SCOPED_GROUPS = """
    SELECT m.campaign_id, MIN(c.synthetic) AS synthetic, COUNT(*) AS total_members
    FROM campaign_members m JOIN cases c ON c.id = m.case_id
    GROUP BY m.campaign_id
    HAVING MIN(c.synthetic) = MAX(c.synthetic) AND MAX(c.channel = 'playground') = 0
"""


def normalise_tokens(text: str) -> list[str]:
    """Lower-cased tokens with identifiers, amounts and digit runs replaced by placeholders."""
    low = (text or "")[:MAX_CASE_CHARS].lower()
    for pattern, sentinel in ((_URL_RE, "qqurlqq"), (_EMAIL_RE, "qqemailqq"), (_UPI_RE, "qqupiqq"),
                              (_AMOUNT_RE, "qqamountqq"), (_PHONE_RE, "qqphoneqq")):
        low = pattern.sub(f" {sentinel} ", low)
    out = []
    for tok in _TOKEN_RE.findall(low):
        if tok in _SENTINELS:
            out.append(_SENTINELS[tok])
        elif any(ch.isdigit() for ch in tok):
            out.append("<num>" if tok.isdigit() else "<id>")
        else:
            out.append(tok)
    return out


def _features(tokens: list[str]) -> tuple[Counter, Counter]:
    words = Counter(tokens)
    words.update(f"{a} {b}" for a, b in zip(tokens, tokens[1:]))
    text = " ".join("#" if t.startswith("<") else t for t in tokens)
    chars = Counter(text[i:i + 4] for i in range(len(text) - 3))
    return words, chars


def _tfidf(docs: list[Counter]) -> list[dict[str, float]]:
    n = len(docs)
    df: Counter = Counter()
    for d in docs:
        df.update(d.keys())
    out = []
    for d in docs:
        vec = {f: (1.0 + math.log(c)) * (math.log((1 + n) / (1 + df[f])) + 1.0) for f, c in d.items()}
        norm = math.sqrt(sum(x * x for x in vec.values()))
        out.append({f: x / norm for f, x in vec.items()} if norm else {})
    return out


def _centroid(vectors: list[dict[str, float]]) -> dict[str, float]:
    c: dict[str, float] = defaultdict(float)
    for v in vectors:
        for f, x in v.items():
            c[f] += x / len(vectors)
    return c


def _cosine(unit: dict[str, float], other: dict[str, float]) -> float:
    norm = math.sqrt(sum(x * x for x in other.values()))
    if not norm or not unit:
        return 0.0
    return sum(x * other.get(f, 0.0) for f, x in unit.items()) / norm


def _displayable(feature: str) -> bool:
    """Shown as a shared phrase: no placeholder, no function word, no very short word."""
    parts = feature.split(" ")
    shortest = 3 if len(parts) > 1 else 4
    return all(not p.startswith("<") and p not in _DISPLAY_STOP and len(p) >= shortest for p in parts)


def _top(weights: dict[str, float], limit: int) -> list[str]:
    ranked = sorted(((f, w) for f, w in weights.items() if _displayable(f)), key=lambda fw: -fw[1])  # stable
    bigrams = [f for f, _ in ranked if " " in f]
    unigrams = [f for f, _ in ranked if " " not in f]
    return (bigrams + unigrams)[:limit]


def _compare(case_tokens: list[str], groups: dict[str, list[list[str]]]) -> dict:
    """CPU part, run in a worker thread: TF-IDF vectors, centroid cosine per group, the best group, the shared
    phrases and a label for a new group."""
    ids = list(groups)
    docs = [_features(case_tokens)] + [_features(t) for cid in ids for t in groups[cid]]
    word_vecs, char_vecs = _tfidf([d[0] for d in docs]), _tfidf([d[1] for d in docs])
    best: dict = {"score": 0.0}
    pos = 1
    for cid in ids:
        n = len(groups[cid])
        w_cent, c_cent = _centroid(word_vecs[pos:pos + n]), _centroid(char_vecs[pos:pos + n])
        pos += n
        w_cos, c_cos = _cosine(word_vecs[0], w_cent), _cosine(char_vecs[0], c_cent)
        score = 0.5 * w_cos + 0.5 * c_cos
        if score > best["score"]:
            shared = {f: x * w_cent[f] for f, x in word_vecs[0].items() if f in w_cent}
            best = {"campaign_id": cid, "score": score, "word_cosine": w_cos, "char_cosine": c_cos,
                    "members_compared": n, "shared": _top(shared, TOP_SHARED)}
    best["label_phrases"] = _top(word_vecs[0], 3)
    return best


def _eligibility(case: dict, messages: int, words: int) -> Optional[str]:
    """Why this case may start a group of its own, or None. A case classified human never does."""
    interaction = case.get("interaction_type") or "unknown"
    if interaction == "human":
        return None
    if interaction in ("automated", "mixed"):
        return f"interaction_type={interaction}"
    if case.get("automation_kind") in AUTOMATED_KINDS:
        return f"automation_kind={case['automation_kind']}"
    if case.get("commercial_intent") in COMMERCIAL_INTENTS:
        return f"commercial_intent={case['commercial_intent']}"
    if messages <= BROADCAST_MAX_MESSAGES and words >= BROADCAST_MIN_WORDS:
        return f"broadcast shape: {messages} inbound message(s), {words} words"
    return None


def _lock(store: Any) -> asyncio.Lock:
    lock = _locks.get(store)
    if lock is None:
        lock = _locks[store] = asyncio.Lock()
    return lock


async def _group_texts(store: Any, synthetic: int) -> dict[str, list[list[str]]]:
    groups = await store._all(
        f"SELECT g.id FROM campaigns g JOIN ({SCOPED_GROUPS}) s ON s.campaign_id = g.id "
        "WHERE s.synthetic = ? ORDER BY g.updated_at DESC LIMIT ?", (synthetic, MAX_CAMPAIGNS))
    if not groups:
        return {}
    ids = [g["id"] for g in groups]
    marks = ",".join("?" * len(ids))
    members = await store._all(
        f"SELECT campaign_id, case_id FROM campaign_members WHERE campaign_id IN ({marks}) "
        f"ORDER BY created_at DESC, case_id", tuple(ids))
    picked: dict[str, list[str]] = {}
    for m in members:
        lst = picked.setdefault(m["campaign_id"], [])
        if len(lst) < MAX_MEMBERS:
            lst.append(m["case_id"])
    case_ids = [c for lst in picked.values() for c in lst]
    texts = await _case_texts(store, case_ids)
    return {cid: [texts[c] for c in lst if texts.get(c)] for cid, lst in picked.items()
            if any(texts.get(c) for c in lst)}


async def _case_texts(store: Any, case_ids: list[str]) -> dict[str, list[str]]:
    """Normalised inbound tokens per case."""
    raw: dict[str, list[str]] = defaultdict(list)
    for i in range(0, len(case_ids), 500):
        chunk = case_ids[i:i + 500]
        marks = ",".join("?" * len(chunk))
        rows = await store._all(
            f"SELECT case_id, text FROM messages WHERE role = 'scammer' AND case_id IN ({marks}) ORDER BY id",
            tuple(chunk))
        for r in rows:
            if len(raw[r["case_id"]]) < MAX_CASE_MESSAGES:
                raw[r["case_id"]].append(r["text"] or "")
    return {cid: normalise_tokens("\n".join(texts)[:MAX_CASE_CHARS]) for cid, texts in raw.items()}


async def _emit(case: dict, result: dict) -> None:
    try:
        from app.events import emit
        from app.runtime import get_runtime
        get_runtime()
        await emit(Event(case_id=case["id"], channel=case["channel"], type="campaign.matched",
                         data={"campaign_id": result["campaign_id"], "similarity": result["similarity"],
                               "new_group": result["new_group"], "threshold": JOIN_THRESHOLD, "note": LEAD_NOTE}))
    except Exception:  # no runtime (scripts, tests) or a bus error: the membership is already stored
        log.debug("campaign.matched not emitted for %s", case.get("id"), exc_info=True)


async def match_case(store: Any, case_id: str) -> Optional[dict]:
    """Group a closed case with earlier cases whose (redacted, normalised) content is similar. Returns
    {"campaign_id", "similarity", "reasons", "new_group"} or None when no group applies. Idempotent: a case that
    is already a member gets its stored membership back. Never raises into the caller."""
    if not all(hasattr(store, a) for a in ("_all", "_one", "_write")):  # test fakes without SQL
        return None
    try:
        async with _lock(store):
            result, case = await _match(store, case_id)
    except Exception:
        log.exception("campaign matching failed for %s", case_id)
        return None
    if result is not None and not result.pop("existing", False):
        await _emit(case, result)
    return result


async def _match(store: Any, case_id: str) -> tuple[Optional[dict], Optional[dict]]:
    case = await store._one("SELECT * FROM cases WHERE id = ?", (case_id,))
    if not case or case["channel"] == "playground":
        return None, None
    member = await store._one("SELECT campaign_id, similarity, reasons FROM campaign_members WHERE case_id = ? "
                              "ORDER BY created_at LIMIT 1", (case_id,))
    if member:
        if not await store._one(f"SELECT 1 FROM ({SCOPED_GROUPS}) WHERE campaign_id = ?", (member["campaign_id"],)):
            return None, case
        return {"campaign_id": member["campaign_id"], "similarity": member["similarity"],
                "reasons": json.loads(member["reasons"] or "[]"), "new_group": False, "existing": True}, case
    count = await store._one("SELECT COUNT(*) AS n FROM messages WHERE case_id = ? AND role = 'scammer'", (case_id,))
    tokens = (await _case_texts(store, [case_id])).get(case_id, [])
    if len(tokens) < MIN_TOKENS:
        return None, case
    eligible = _eligibility(case, int(count["n"]), len(tokens))
    groups = await _group_texts(store, case["synthetic"])
    best = await asyncio.to_thread(_compare, tokens, groups)
    now = utc_now()
    if best["score"] >= JOIN_THRESHOLD:
        similarity = round(best["score"], 4)
        reasons = [
            {"code": "similarity", "score": similarity, "threshold": JOIN_THRESHOLD,
             "word_cosine": round(best["word_cosine"], 4), "char_cosine": round(best["char_cosine"], 4),
             "members_compared": best["members_compared"]},
            {"code": "shared_phrases", "values": best["shared"]},
            {"code": "eligibility", "detail": eligible or "joined on similarity; would not start a group alone"},
            {"code": "note", "detail": LEAD_NOTE},
        ]
        campaign_id, new_group = best["campaign_id"], False
    elif eligible:
        similarity = 1.0  # the founding member is its own centroid
        reasons = [
            {"code": "new_group", "best_existing_score": round(best["score"], 4) if groups else None,
             "threshold": JOIN_THRESHOLD},
            {"code": "eligibility", "detail": eligible},
            {"code": "distinctive_phrases", "values": best["label_phrases"]},
            {"code": "note", "detail": LEAD_NOTE},
        ]
        campaign_id, new_group = "cg_" + secrets.token_hex(6), True
        prefix = case.get("automation_kind") if case.get("automation_kind") in AUTOMATED_KINDS else (
            case.get("commercial_intent") if case.get("commercial_intent") in COMMERCIAL_INTENTS else "broadcast")
        label = (prefix + ": " + " / ".join(best["label_phrases"]))[:120]
        await store._write("INSERT INTO campaigns (id, label, kind, created_at, updated_at) VALUES (?,?,?,?,?)",
                           (campaign_id, label, "content_similarity", now, now))
    else:
        return None, case
    await store._write("INSERT OR IGNORE INTO campaign_members (campaign_id, case_id, similarity, reasons, "
                       "created_at) VALUES (?,?,?,?,?)",
                       (campaign_id, case_id, similarity, json.dumps(reasons, ensure_ascii=False), now))
    await store._write("UPDATE campaigns SET updated_at = ? WHERE id = ?", (now, campaign_id))
    return {"campaign_id": campaign_id, "similarity": similarity, "reasons": reasons, "new_group": new_group}, case


async def list_campaigns(store: Any, start: Optional[datetime] = None, end: Optional[datetime] = None,
                         limit: int = 100) -> list[dict]:
    """Groups with their member counts, largest first. With start/end (aware datetimes, [start, end)), only
    member cases created in that window are counted and groups without one are left out; total_members is
    always the whole group."""
    from app.stats import parse_utc
    groups = await store._all(
        "SELECT g.id, g.label, g.kind, g.created_at, g.updated_at, s.total_members "
        f"FROM campaigns g JOIN ({SCOPED_GROUPS}) s ON s.campaign_id = g.id")
    sql = ("SELECT m.campaign_id, c.created_at, c.synthetic, c.interaction_type, c.commercial_intent "
           "FROM campaign_members m JOIN cases c ON c.id = m.case_id")
    params: tuple = ()
    if start is not None and end is not None:  # coarse string filter with a day of slack, exact check below
        sql += " WHERE c.created_at >= ? AND c.created_at < ?"
        params = ((start - timedelta(days=1)).date().isoformat(), (end + timedelta(days=2)).date().isoformat())
    stats: dict[str, dict] = {}
    for r in await store._all(sql, params):
        dt = parse_utc(r["created_at"])
        if start is not None and end is not None and (dt is None or not start <= dt < end):
            continue
        s = stats.setdefault(r["campaign_id"], {"members": 0, "synthetic_members": 0, "first_case_at": None,
                                                "last_case_at": None, "interaction_type": Counter(),
                                                "commercial_intent": Counter()})
        s["members"] += 1
        s["synthetic_members"] += 1 if r["synthetic"] else 0
        s["first_case_at"] = min(filter(None, (s["first_case_at"], r["created_at"])))
        s["last_case_at"] = max(filter(None, (s["last_case_at"], r["created_at"])))
        s["interaction_type"][r["interaction_type"] or "unknown"] += 1
        s["commercial_intent"][r["commercial_intent"] or "unknown"] += 1
    out = []
    for g in groups:
        s = stats.get(g["id"])
        if s is None:
            continue
        out.append({**g, **s, "interaction_type": dict(s["interaction_type"]),
                    "commercial_intent": dict(s["commercial_intent"])})
    out.sort(key=lambda g: g["updated_at"] or "", reverse=True)
    out.sort(key=lambda g: g["members"], reverse=True)  # stable: largest first, then most recently updated
    return out[:max(1, limit)]


async def campaign_detail(store: Any, campaign_id: str) -> Optional[dict]:
    """One group with its members (case facts, similarity and reasons), oldest membership first; None if unknown."""
    if not CAMPAIGN_ID_RE.match(campaign_id or ""):
        return None
    group = await store._one(f"SELECT g.* FROM campaigns g JOIN ({SCOPED_GROUPS}) s ON s.campaign_id = g.id "
                             "WHERE g.id = ?", (campaign_id,))
    if not group:
        return None
    rows = await store._all(
        "SELECT m.case_id, m.similarity, m.reasons, m.created_at AS joined_at, c.channel, "
        "c.created_at AS case_created_at, c.interaction_type, c.automation_kind, c.commercial_intent, "
        "c.fraud_assessment, c.synthetic FROM campaign_members m JOIN cases c ON c.id = m.case_id "
        "WHERE m.campaign_id = ? ORDER BY m.created_at, m.case_id LIMIT ?", (campaign_id, MAX_DETAIL_MEMBERS + 1))
    members = [{**r, "reasons": json.loads(r["reasons"] or "[]")} for r in rows[:MAX_DETAIL_MEMBERS]]
    return {"campaign": group, "members": members, "truncated": len(rows) > MAX_DETAIL_MEMBERS,
            "threshold": JOIN_THRESHOLD, "note": LEAD_NOTE}
