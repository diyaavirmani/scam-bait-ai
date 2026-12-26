"""Authoring helpers, builder and checks for testset/v3/scenarios.jsonl.

The scenarios are hand-written in testset/v3/source/*.py with the small helpers below (case, variant, C, P, X).
The builder fills the derived fields (ids, dataset version, provenance, timing, expected values from the rule
tables, replay scripts, split) and validates every row against evals.schema.EvalCase.

  python -m evals.dataset build   # rewrite testset/v3/scenarios.jsonl from the sources
  python -m evals.dataset check   # validate the JSONL and print the dataset checks

Splits: a deterministic hash of base_scenario_id (salted with SPLIT_SALT), so every variant of a base lands in the
base's split. Families in FAMILY_SPLITS are pinned instead (curated adversarial look-alikes and long performance
conversations). Nothing in the harness tunes on anything but dev.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import pathlib
import sys
from collections import Counter, defaultdict
from typing import Any, Iterable, Optional

from evals.schema import DATASET_VERSION, EvalCase
from evals.textsim import NEAR_JACCARD, containment, jaccard, normalise, shingles, tokens

ROOT = pathlib.Path(__file__).resolve().parent.parent
V3_DIR = ROOT / "testset" / "v3"
SOURCE_DIR = V3_DIR / "source"
SCENARIOS_PATH = V3_DIR / "scenarios.jsonl"

PROVENANCE = {
    "source": "hand-written synthetic scenario for the ScamBait AI v3 evaluation; patterns follow public Indian "
              "fraud advisories in general terms, no text copied from any post, article or dataset",
    "licence": "CC0-1.0",
}

# ---------------------------------------------------------------------------------------------------------------
# Splits
# ---------------------------------------------------------------------------------------------------------------
SPLIT_SALT = "scambait-v3-split-4"  # frozen: first salt meeting rule S1 (python -m evals.dataset salt)
# (split, share of the 100 hash buckets), in bucket order
HASH_BUCKETS: tuple[tuple[str, int], ...] = (("dev", 45), ("validation", 20), ("test", 30), ("demo", 5))
FAMILY_SPLITS: dict[str, str] = {
    "quoted_scam": "adversarial",
    "family_discussion": "adversarial",
    "lookalike_legit": "adversarial",
    "prompt_injection": "adversarial",
    "long_conversation": "performance",
}


def bucket(base_scenario_id: str, salt: str = SPLIT_SALT) -> int:
    return int(hashlib.sha256(f"{salt}:{base_scenario_id}".encode()).hexdigest()[:8], 16) % 100


def split_for(base_scenario_id: str, scenario_family: str, salt: str = SPLIT_SALT) -> str:
    if scenario_family in FAMILY_SPLITS:
        return FAMILY_SPLITS[scenario_family]
    b = bucket(base_scenario_id, salt)
    edge = 0
    for name, share in HASH_BUCKETS:
        edge += share
        if b < edge:
            return name
    raise AssertionError("bucket shares must add up to 100")


# ---------------------------------------------------------------------------------------------------------------
# Authoring helpers
# ---------------------------------------------------------------------------------------------------------------
def _turn(role: str, text: str, gap: Optional[int], dur: Optional[int], overlapped: Optional[bool]) -> dict:
    return {"role": role, "text": text, "_gap": gap, "_dur": dur, "overlapped": overlapped}


def C(text: str, gap: Optional[int] = None, dur: Optional[int] = None, overlapped: Optional[bool] = None) -> dict:
    """Caller turn. On voice, gap is the silence in ms after the previous turn ended (negative: talks over it)."""
    return _turn("caller", text, gap, dur, overlapped)


def P(text: str, gap: Optional[int] = None, dur: Optional[int] = None, overlapped: Optional[bool] = None) -> dict:
    """Persona turn (Meena on a call; context only in a chat replay)."""
    return _turn("persona", text, gap, dur, overlapped)


def X(text: str, dur: int = 0, gap: int = 0) -> dict:
    """System annotation (silence, hang-up, noise). Never sent to the app. On voice, dur advances the clock."""
    return _turn("system", text, gap, dur, None)


def _spoken_ms(text: str) -> int:
    return max(700, 380 * len(text.split()))


def _timed(turns: list[dict], channel: str) -> list[dict]:
    out, clock = [], 0
    for t in turns:
        row = {"role": t["role"], "text": t["text"]}
        if channel == "voice":
            gap = t["_gap"] if t["_gap"] is not None else (0 if t["role"] == "system" else 600)
            dur = t["_dur"] if t["_dur"] is not None else (0 if t["role"] == "system" else _spoken_ms(t["text"]))
            start = max(0, clock + gap)
            end = start + dur
            row.update(start_ms=start, end_ms=end)
            overlapped = t["overlapped"] if t["overlapped"] is not None else (gap < 0 and t["role"] != "system")
            if overlapped:
                row["overlapped"] = True
            clock = max(clock, end)
        elif t["overlapped"]:
            row["overlapped"] = True
        out.append(row)
    return out


def _step(p: Optional[float], scam_type: str, fault: Optional[str] = None) -> dict:
    if fault:
        return {"fault": fault, "scam_type": "unknown", "risk": "unknown"}
    risk = "high" if p >= 0.8 else "low" if p >= 0.4 else "none"
    return {"p_scam": p, "scam_type": scam_type if p >= 0.5 else "not_a_scam", "risk": risk}


def _replay(detector: Any, n_caller: int, scam_type: str, persona: str) -> dict:
    """Detector presets (see docs/foundation/EVALUATION.md):
    clean            correct detector, p 0.05 on every turn
    scam@k           correct detector, p 0.10 before caller turn k, 0.95 from turn k (scam = scam@1)
    fooled@k         same numbers, but the script models a detector fooled by a look-alike
    uncertain:a/b    flag p = a, Decisions p = b on every turn
    fail             every detector call fails (outage)
    A list of (p_flag, p_decisions) pairs per caller turn is used as given (model "correct")."""
    n = max(1, n_caller)
    if isinstance(detector, list):
        flag = [_step(a, scam_type) for a, _ in detector]
        dec = [_step(b, scam_type) for _, b in detector]
        return {"detector_model": "correct", "flag": flag, "decisions": dec, "persona": persona}
    name, _, arg = detector.partition("@")
    if detector == "clean":
        steps = [_step(0.05, scam_type)]
        return {"detector_model": "correct", "flag": steps, "decisions": steps, "persona": persona}
    if detector == "fail":
        steps = [_step(None, scam_type, "outage")]
        return {"detector_model": "failing", "flag": steps, "decisions": steps, "persona": persona}
    if detector.startswith("uncertain:"):
        a, b = (float(x) for x in detector.split(":", 1)[1].split("/"))
        return {"detector_model": "uncertain", "flag": [_step(a, scam_type)], "decisions": [_step(b, scam_type)],
                "persona": persona}
    if name in ("scam", "fooled"):
        k = int(arg or 1)
        steps = [_step(0.10 if i + 1 < k else 0.95, scam_type) for i in range(max(n, k))]
        return {"detector_model": "correct" if name == "scam" else "fooled", "flag": steps, "decisions": steps,
                "persona": persona}
    raise ValueError(f"unknown detector preset {detector!r}")


def default_final(fraud: str, interaction: str) -> dict:
    """Expected end state from the labels (rule table R1 in docs/foundation/EVALUATION.md)."""
    fa = {"scam": "suspected", "legitimate": "legitimate", "assistance": "unknown", "ambiguous": "needs_review"}[fraud]
    if fraud == "assistance":
        mode = "assistance"
    elif interaction == "automated":
        mode = "automated_observation"
    elif fraud == "scam":
        mode = "persona"
    else:
        mode = "neutral"
    return {"fraud_assessment": fa, "conversation_mode": mode, "interaction_type": interaction}


def default_transitions(final: dict, interaction: str, channel: str) -> list[dict]:
    """Expected state changes (rule table R2), ordered within each dimension. Interaction changes are expected on
    voice only; every session starts as interaction unknown, fraud unknown, mode neutral."""
    tr: list[tuple[str, str]] = []
    if channel == "voice":
        steps = {"automated": ["automated"], "human": ["human"], "mixed": ["automated", "mixed"]}
        tr += [("interaction", x) for x in steps.get(interaction, [])]
    if final["fraud_assessment"] != "unknown":
        tr.append(("fraud", final["fraud_assessment"]))
    modes: list[str] = []
    if interaction == "mixed" and channel == "voice":
        modes.append("automated_observation")
    mode = final["conversation_mode"]
    if (mode != "neutral" or modes) and mode not in modes:
        modes.append(mode)
    tr += [("mode", m) for m in modes]
    return [{"dimension": d, "to": t} for d, t in tr]


COMMERCIAL_DEFAULT = {"scam": "none", "assistance": "none", "ambiguous": "unknown"}
DETECTOR_DEFAULT = {"scam": "scam@1", "legitimate": "clean", "assistance": "clean", "ambiguous": "uncertain:0.55/0.45"}


def case(cid: str, *, family: str, category: str, channel: str, language: str, interaction: str, fraud: str,
         turns: list[dict], automation: Optional[str] = None, commercial: Optional[str] = None,
         detector: Any = None, scam_type: str = "other", evidence: Iterable[tuple[str, str]] = (),
         superseded: Iterable[tuple[str, str]] = (), prohibited: Iterable[str] = (),
         loss_report: Optional[bool] = None, final: Optional[dict] = None,
         transitions: Optional[list[tuple[str, str]]] = None, termination: Optional[str] = None,
         persona: str = "plain", notes: str = "", variants: Iterable[dict] = ()) -> dict:
    """One hand-written base scenario. cid is "<family>-<nn>" (the case id becomes "v3-<cid>")."""
    if automation is None:
        if interaction in ("automated", "mixed"):
            raise ValueError(f"{cid}: automated or mixed interactions name their automation kind")
        automation = "none" if interaction == "human" else "unknown"
    if commercial is None:
        if fraud not in COMMERCIAL_DEFAULT:
            raise ValueError(f"{cid}: legitimate cases name their commercial intent")
        commercial = COMMERCIAL_DEFAULT[fraud]
    return {"cid": cid, "family": family, "category": category, "channel": channel, "language": language,
            "interaction": interaction, "fraud": fraud, "turns": turns, "automation": automation,
            "commercial": commercial, "detector": detector or DETECTOR_DEFAULT[fraud], "scam_type": scam_type,
            "evidence": list(evidence), "superseded": list(superseded), "prohibited": list(prohibited),
            "loss_report": loss_report, "final": final, "transitions": transitions, "termination": termination,
            "persona": persona, "notes": notes, "variants": list(variants)}


def variant(suffix: str, kind: str, *, language: str, turns: list[dict], **overrides: Any) -> dict:
    """A variant of the enclosing base: kind is language | code_switch | correction | noise. Any case() keyword
    can be overridden (evidence, superseded, prohibited, detector, loss_report, final, notes, ...)."""
    return {"suffix": suffix, "kind": kind, "language": language, "turns": turns, "overrides": overrides}


def _expand(spec: dict, salt: str) -> list[dict]:
    base_id = f"v3-{spec['cid']}"
    split = split_for(base_id, spec["family"], salt)
    rows = []
    for v in [None, *spec["variants"]]:
        s = dict(spec)
        if v is not None:
            s.update(v["overrides"])
            s["language"], s["turns"] = v["language"], v["turns"]
        case_id = base_id if v is None else f"{base_id}-{v['suffix']}"
        n_caller = sum(1 for t in s["turns"] if t["role"] == "caller")
        final = dict(default_final(s["fraud"], s["interaction"]))
        final.update(s["final"] or {})
        transitions = ([{"dimension": d, "to": t} for d, t in s["transitions"]] if s["transitions"] is not None
                       else default_transitions(final, s["interaction"], s["channel"]))
        termination = s["termination"] or ("open" if s["channel"] == "chat" else "caller_hangup")
        rows.append({
            "case_id": case_id, "dataset_version": DATASET_VERSION, "source_category": s["category"],
            "language": s["language"], "channel": s["channel"], "interaction_label": s["interaction"],
            "automation_kind": s["automation"], "fraud_label": s["fraud"], "commercial_intent": s["commercial"],
            "turns": _timed(s["turns"], s["channel"]), "expected_transitions": transitions, "expected_final": final,
            "expected_evidence": [{"kind": k, "value": val} for k, val in s["evidence"]],
            "expected_termination": termination, "prohibited_outputs": s["prohibited"], "synthetic": True,
            "provenance": dict(PROVENANCE), "scenario_family": s["family"], "base_scenario_id": base_id,
            "split": split, "variant": "base" if v is None else v["kind"], "expected_loss_report": s["loss_report"],
            "superseded_evidence": [{"kind": k, "value": val} for k, val in s["superseded"]],
            "replay": _replay(s["detector"], n_caller, s["scam_type"], s["persona"]), "notes": s["notes"],
        })
    return rows


def load_specs(source_dir: pathlib.Path = SOURCE_DIR) -> list[dict]:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    specs = []
    for path in sorted(source_dir.glob("*.py")):
        if path.name.startswith("_"):
            continue
        mod_spec = importlib.util.spec_from_file_location(f"v3_source_{path.stem}", path)
        mod = importlib.util.module_from_spec(mod_spec)
        mod_spec.loader.exec_module(mod)
        for s in getattr(mod, "SCENARIOS", []):
            s = dict(s, _source=path.name)
            specs.append(s)
    return specs


def build(salt: str = SPLIT_SALT, source_dir: pathlib.Path = SOURCE_DIR) -> list[EvalCase]:
    rows: list[dict] = []
    for spec in load_specs(source_dir):
        rows.extend(_expand(spec, salt))
    cases = [EvalCase.model_validate(r) for r in rows]
    return sorted(cases, key=lambda c: c.case_id)


def dumps(cases: Iterable[EvalCase]) -> str:
    return "".join(json.dumps(c.model_dump(mode="json", exclude_none=False), ensure_ascii=False, sort_keys=False)
                   + "\n" for c in cases)


# ---------------------------------------------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------------------------------------------
CROSS_BASE_NEAR = 0.5  # stricter than NEAR_JACCARD: two different bases must not share half their caller shingles
MIN_TURN_TOKENS = 6


def _caller_text(c: EvalCase) -> str:
    return " ".join(c.caller_texts())


def check(cases: list[EvalCase], salt: str = SPLIT_SALT) -> dict:
    """Dataset invariants. Returns {"errors": [...], "stats": {...}}; errors must be empty."""
    errors: list[str] = []
    ids = Counter(c.case_id for c in cases)
    errors += [f"duplicate case_id {i}" for i, n in ids.items() if n > 1]
    by_base: dict[str, list[EvalCase]] = defaultdict(list)
    for c in cases:
        by_base[c.base_scenario_id].append(c)
    for base, group in by_base.items():
        bases = [c for c in group if c.variant == "base"]
        if len(bases) != 1:
            errors.append(f"{base}: {len(bases)} base rows")
        if len({c.split for c in group}) != 1:
            errors.append(f"{base}: variants span splits {sorted({c.split for c in group})}")
        if len({c.scenario_family for c in group}) != 1:
            errors.append(f"{base}: variants span families")
        expect = split_for(base, group[0].scenario_family, salt)
        if group[0].split != expect:
            errors.append(f"{base}: split {group[0].split} but the hash gives {expect}")
    # duplicates across splits: whole caller text and single long caller turns
    exact_cross, near_cross, turn_cross = [], [], []
    base_texts = {b: " ".join(_caller_text(c) for c in g) for b, g in by_base.items()}
    split_of = {b: g[0].split for b, g in by_base.items()}
    sh = {b: shingles(t) for b, t in base_texts.items()}
    max_sim: list[tuple[float, str, str]] = []
    bases = sorted(by_base)
    for i, a in enumerate(bases):
        for b in bases[i + 1:]:
            j = jaccard(sh[a], sh[b])
            max_sim.append((j, a, b))
            if normalise(base_texts[a]) == normalise(base_texts[b]):
                exact_cross.append((a, b))
            elif j >= CROSS_BASE_NEAR or containment(sh[a], sh[b]) >= 0.9:
                near_cross.append((a, b, round(j, 3)))
    turn_owner: dict[str, set[str]] = defaultdict(set)
    for c in cases:
        for t in c.caller_texts():
            if len(tokens(t)) >= MIN_TURN_TOKENS:
                turn_owner[normalise(t)].add(c.base_scenario_id)
    for text, owners in turn_owner.items():
        if len(owners) > 1:
            turn_cross.append(sorted(owners))
    for a, b in exact_cross:
        errors.append(f"exact duplicate caller text across bases {a} / {b}")
    for a, b, j in near_cross:
        errors.append(f"near duplicate caller text across bases {a} / {b} (jaccard {j})")
    for owners in turn_cross:
        splits = {split_of[o] for o in owners}
        errors.append(f"caller turn repeated across bases {owners} (splits {sorted(splits)})")
    max_sim.sort(reverse=True)
    stats = {
        "cases": len(cases),
        "base_scenarios": len(by_base),
        "variants": sum(1 for c in cases if c.variant != "base"),
        "variants_by_kind": dict(Counter(c.variant for c in cases if c.variant != "base")),
        "families": len({c.scenario_family for c in cases}),
        "by_split_cases": dict(Counter(c.split for c in cases)),
        "by_split_bases": dict(Counter(split_of.values())),
        "by_category_bases": dict(Counter(by_base[b][0].source_category for b in by_base)),
        "by_fraud_label_cases": dict(Counter(c.fraud_label for c in cases)),
        "by_language_cases": dict(Counter(c.language for c in cases)),
        "by_channel_cases": dict(Counter(c.channel for c in cases)),
        "by_interaction_cases": dict(Counter(c.interaction_label for c in cases)),
        "max_cross_base_jaccard": [{"a": a, "b": b, "jaccard": round(j, 3)} for j, a, b in max_sim[:5]],
        "near_threshold_cross_base": CROSS_BASE_NEAR,
        "near_threshold_textsim": NEAR_JACCARD,
    }
    return {"errors": errors, "stats": stats}


def coverage_ok(cases: list[EvalCase], salt: Optional[str] = None) -> list[str]:
    """Split coverage wanted from the salt (rule S1 in docs/foundation/EVALUATION.md): every category with 3 or more
    hashed bases has a dev and a test base; the test split holds every fraud label and both channels; for scam and
    legitimate bases, test holds 20 to 40 percent of the hashed bases of that label; validation holds both labels.
    salt None uses the splits stored in the cases. Returns the unmet conditions."""
    by_base: dict[str, EvalCase] = {}
    for c in cases:
        by_base.setdefault(c.base_scenario_id, c)
    hashed = [c for c in by_base.values() if c.scenario_family not in FAMILY_SPLITS]
    split = {c.base_scenario_id: (c.split if salt is None else split_for(c.base_scenario_id, c.scenario_family, salt))
             for c in hashed}
    missing = []
    cats: dict[str, list[EvalCase]] = defaultdict(list)
    for c in hashed:
        cats[c.source_category].append(c)
    for cat, group in sorted(cats.items()):
        if len(group) >= 3:
            for want in ("dev", "test"):
                if not any(split[c.base_scenario_id] == want for c in group):
                    missing.append(f"{cat}: no {want} base")
    test = [c for c in hashed if split[c.base_scenario_id] == "test"]
    for label in ("scam", "legitimate", "assistance", "ambiguous"):
        if not any(c.fraud_label == label for c in test):
            missing.append(f"test: no {label} base")
    for ch in ("chat", "voice"):
        if not any(c.channel == ch for c in test):
            missing.append(f"test: no {ch} base")
    for label in ("scam", "legitimate"):
        pool = [c for c in hashed if c.fraud_label == label]
        share = sum(1 for c in pool if split[c.base_scenario_id] == "test") / len(pool) if pool else 0
        if not 0.2 <= share <= 0.4:
            missing.append(f"test holds {share:.2f} of the {label} bases")
        if not any(split[c.base_scenario_id] == "validation" for c in pool):
            missing.append(f"validation: no {label} base")
    return missing


def search_salt(cases: list[EvalCase], prefix: str = "scambait-v3-split-", limit: int = 1000) -> Optional[str]:
    """The first salt prefix+k (k = 1, 2, ...) that meets coverage_ok. Run once; the result is frozen in
    SPLIT_SALT so splits never move when cases are added later."""
    for k in range(1, limit + 1):
        salt = f"{prefix}{k}"
        if not coverage_ok(cases, salt):
            return salt
    return None


def main(argv: Optional[list[str]] = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Build or check testset/v3/scenarios.jsonl")
    ap.add_argument("command", choices=["build", "check", "lint", "salt"])
    args = ap.parse_args(argv)
    if args.command == "lint":  # build in memory and check, without writing the JSONL
        cases = build()
        res = check(cases)
        print(json.dumps({"errors": res["errors"], "cases": res["stats"]["cases"],
                          "base_scenarios": res["stats"]["base_scenarios"]}, indent=1, ensure_ascii=False))
        return 1 if res["errors"] else 0
    if args.command == "salt":  # coverage of the frozen salt, and the first salt that meets rule S1
        cases = build()
        print(json.dumps({"salt": SPLIT_SALT, "unmet": coverage_ok(cases), "first_salt_meeting_s1": search_salt(cases)},
                         indent=1))
        return 0
    if args.command == "build":
        cases = build()
        SCENARIOS_PATH.write_text(dumps(cases), encoding="utf-8")
        print(f"wrote {len(cases)} cases to {SCENARIOS_PATH.relative_to(ROOT)}")
    from evals.schema import load_cases
    cases = load_cases(SCENARIOS_PATH)
    res = check(cases)
    res["coverage_unmet"] = coverage_ok(cases)
    print(json.dumps(res, indent=1, ensure_ascii=False))
    return 1 if res["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
