"""Scammer networks: cases that share an identical identifier (exact match on normalised values, no ML).

Two cases are linked when they share at least one (field, normalised value) in intel_items. Links are merged with
union-find, so A-B and B-C form one network. Only groups of 2 or more cases are networks.

Only suspected and confirmed cases take part (store.network_rows): a legitimate or undecided chat is never
put in a scammer network, whatever identifiers it shares. Nor is an assistance case (the sender reported a loss), a
value the sender retracted or cast doubt on, or a value a reviewer rejected (app.evidence.network_exclusions). A
network is a lead for human review, not a finding: every shared identifier lists the case and message it came from.
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit

log = logging.getLogger("scambait.networks")

# Only identifiers that point at one scammer or one asset. Names, organisations, amounts, IFSC codes (a whole bank
# branch) and reference codes are too generic to link cases on.
LINK_KINDS = ("upi", "phone", "bank_account", "card", "url", "apk", "email", "crypto_wallet", "social_handle")

_DIGITS = re.compile(r"\D+")

# Big shared platforms: many unrelated people use the same host and path (a calendar invite, a meeting room, a
# store page), and the query or path is what tells two links apart. On these hosts a link is matched on host, path
# and query (tracking parameters removed), and a bare host never links cases.
COMMON_HOSTS = (
    "google.com", "goo.gl", "youtube.com", "youtu.be", "zoom.us", "microsoft.com", "live.com", "office.com",
    "outlook.com", "whatsapp.com", "wa.me", "t.me", "telegram.me", "telegram.org", "facebook.com", "fb.com",
    "instagram.com", "linkedin.com", "x.com", "twitter.com", "apple.com", "icloud.com", "amazon.in", "amazon.com",
    "flipkart.com", "paytm.com", "phonepe.com", "bit.ly", "tinyurl.com", "calendly.com", "github.com",
)
_TRACKING = frozenset({"fbclid", "gclid", "igshid", "si", "ref_src"})  # plus every utm_* parameter


def _common_host(host: str) -> bool:
    return any(host == h or host.endswith("." + h) for h in COMMON_HOSTS)


def _query_key(query: str) -> str:
    pairs = [(k, v) for k, v in parse_qsl(query, keep_blank_values=True)
             if not (k.lower().startswith("utm_") or k.lower() in _TRACKING)]
    return urlencode(sorted(pairs))


def normalise(kind: str, value: str) -> str:
    """Normalised value used for exact matching. Empty string means: do not link on this item."""
    v = (value or "").strip()
    if not v:
        return ""
    if kind == "phone":
        d = _DIGITS.sub("", v)
        return d[-10:] if len(d) >= 10 else d
    if kind in ("bank_account", "card"):
        return _DIGITS.sub("", v)
    if kind in ("url", "apk"):
        raw = v if "://" in v else "http://" + v
        try:
            parts = urlsplit(raw)
        except ValueError:
            return v.lower()
        host = (parts.hostname or "").lower()
        path = parts.path.rstrip("/")
        if _common_host(host):
            query = _query_key(parts.query)
            if not path and not query:
                return ""  # a bare shared platform (google.com, zoom.us) says nothing about who sent it
            return host + path + ("?" + query if query else "")
        return host + path  # a scam domain: per-victim query tokens are dropped so one campaign links up
    return v.lower()


class _UnionFind:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[x] != root:  # path compression
            self.parent[x], x = root, self.parent[x]
        return root

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def build_networks(rows: list[dict], *, visitor_only: bool = False) -> list[dict]:
    """rows: {case_id, kind, norm, first_seen, scam_type, created_at, message_id}. Returns networks, largest
    first. Each shared identifier carries its evidence: the case and source message of every occurrence."""
    by_key: dict[tuple[bool, str, str], dict[str, str]] = {}
    sources: dict[tuple[str, str, str], Optional[int]] = {}
    case_info: dict[str, dict] = {}
    for r in rows:
        if (r.get("channel") == "playground") != visitor_only or r["kind"] not in LINK_KINDS or not r["norm"]:
            continue
        # Separate before union-find. A synthetic case must never bridge two private networks.
        seen = by_key.setdefault((bool(r.get("synthetic")), r["kind"], r["norm"]), {})
        prev = seen.get(r["case_id"])
        if prev is None or r["first_seen"] < prev:
            seen[r["case_id"]] = r["first_seen"]
            sources[(r["kind"], r["norm"], r["case_id"])] = r.get("message_id")
        case_info[r["case_id"]] = {"provisional": r.get("fraud_assessment") != "confirmed",
                                   "scam_type": r.get("scam_type") or "unknown", "created_at": r.get("created_at") or ""}
    uf = _UnionFind()
    shared_keys = {}
    for key, cases in by_key.items():
        _, kind, norm = key
        if len(cases) < 2:
            continue
        # Widely recurring generic landing pages can bridge unrelated cases.
        # Suppress that edge only, retaining independent handles and deep links.
        if kind == "url" and len(cases) >= 3 and norm.partition("/")[2].casefold() in {
                "", "home", "login", "index", "index.html", "info", "start", "signin", "help", "support"}:
            continue
        shared_keys[key] = cases
    for cases in shared_keys.values():
        ids = sorted(cases)
        for other in ids[1:]:
            uf.union(ids[0], other)
    groups: dict[str, set[str]] = {}
    for cases in shared_keys.values():
        for cid in cases:
            groups.setdefault(uf.find(cid), set()).add(cid)
    out = []
    for members in groups.values():
        if len(members) < 2:
            continue
        shared, times = [], []
        for (_, kind, norm), cases in sorted(shared_keys.items()):
            inside = {c: t for c, t in cases.items() if c in members}
            if len(inside) >= 2:
                shared.append({"field": kind, "value": norm, "case_count": len(inside),
                               "evidence": [{"case_id": c, "message_id": sources.get((kind, norm, c))}
                                            for c in sorted(inside)]})
                times.extend(inside.values())
        ordered = sorted(members, key=lambda c: (case_info[c]["created_at"], c))
        out.append({
            "network_id": "net_" + ordered[0].removeprefix("c_"),
            "case_ids": ordered,
            "shared": shared,
            "first_seen": min(times) if times else None,
            "last_seen": max(times) if times else None,
            "scam_types": sorted({case_info[c]["scam_type"] for c in members} - {"unknown", "", "not_a_scam"}),
            "status": "lead",
            "provisional": any(case_info[c]["provisional"] for c in members),
        })
    out.sort(key=lambda n: (-len(n["case_ids"]), n["network_id"]))
    return out


async def compute_networks(store) -> list[dict]:
    from app.evidence import network_exclusions
    return build_networks(await network_exclusions(store, await store.network_rows()))


def network_for_case(networks: list[dict], case_id: str) -> Optional[dict]:
    return next((n for n in networks if case_id in n["case_ids"]), None)


_lock = asyncio.Lock()
_last_sent: dict[str, Any] = {}


async def on_intel_extracted(bus, event) -> None:
    """Recompute after every intel.extracted and emit network.updated for a network that changed. Never raises."""
    store = getattr(bus, "store", None)
    if store is None or not hasattr(store, "network_rows") or not event.case_id:
        return
    from app.models import Event
    try:
        async with _lock:
            net = network_for_case(await compute_networks(store), event.case_id)
            if net is None:
                return
            signature = (tuple(net["case_ids"]), tuple((s["field"], s["value"], s["case_count"]) for s in net["shared"]))
            if _last_sent.get(net["network_id"]) == signature:
                return
            _last_sent[net["network_id"]] = signature
        await bus.emit(Event(case_id=event.case_id, channel=event.channel, type="network.updated",
                             data={"network_id": net["network_id"], "case_ids": net["case_ids"],
                                   "shared": net["shared"]}))
    except Exception:
        log.exception("network recompute failed")
