"""The one authoritative resolver for the fraud assessment. Pure functions: app.orchestrator runs them under the
per-case state lock against the committed snapshot and commits the plan they return.

Precedence, highest first:
1. Closed lifecycle: nothing reopens a closed case. A result of work dispatched before the close still updates the
   fraud assessment (a late verdict), never the mode; work is never dispatched after the close.
2. Human review: rejected_by_reviewer is final legitimate, confirmed_by_reviewer is confirmed; no detector result
   changes either. more_info_required changes nothing.
3. Assistance (victim report): the person is never a suspect. Detector results are discarded; a detector-made
   "suspected" becomes needs_review so no suspect record, export or network link is made from it. A loss claim
   only makes a victim report when the case holds no fraud suspicion yet (scam_signal): a sender already suspected
   of fraud who claims a loss ("I lost my rent money") gets a safe reply, fraud needs_review (loss_claim_disputed),
   the persona paused, and detection and extraction keep running until a final verdict or a reviewer decides. A
   reviewer's confirmed_scam on a victim report confirms that the reported fraud is real and keeps the person a
   victim (assistance, no suspect fields, no persona). Only a reviewer who also says the loss claim was the
   sender's own trick (loss_claim_by_sender) clears the victim report (reason reviewer_loss_claim_by_sender).
4. Detector final verdict (chat ensemble, chat recheck, call batch).
5. Provisional verdict (chat fast stage, per-utterance Decisions on a call).
6. Detector failure (error, timeout, no detector answered).

Versioning: every detector request takes a sequence number at dispatch. Final and provisional results are tracked
separately: a final result is stale only against a newer applied final result, a provisional result against a
newer applied final or provisional result (stale_result). A result that changes nothing does not count as
applied, so a no-op provisional check never hides an older final verdict. A final not_scam dispatched before the
provisional scam that made the case suspected is discarded too (older_than_provisional): it never saw the words
that provisional judged, so it cannot overturn it; the call path then judges the newer lines in a fresh batch at
once. Within the detector tiers:
- failure: unknown -> needs_review (engagement restricted); never changes any other value.
- provisional scam: unknown or needs_review after a failure -> suspected; legitimate (a final verdict) ->
  needs_review, because a newer provisional scam contradicts it. A provisional not_scam never changes anything.
- final scam: -> suspected, except after conflicting final verdicts (needs_review stays for a person).
- final not_scam: suspected on a provisional basis -> legitimate (the final overturns it), unless the final is
  older than that provisional (discarded, see above); suspected on a final basis -> needs_review (conflicting
  final verdicts); unknown or needs_review after a failure -> legitimate.
- needs_review after a disputed loss claim (basis disputed): a final scam -> suspected (conflict_resolved), a final
  not_scam -> legitimate; a provisional result changes nothing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Optional

from app.orchestrator.session import ENGAGEABLE_FRAUD, Change, Snapshot

ResultKind = Literal["provisional", "final", "failure"]
# basis: how the current fraud value was reached (rebuilt from the last fraud transition after a restart)
BASIS_BY_REASON = {
    "provisional_scam": "provisional",
    "detector_final_scam": "final", "detector_final_legit": "final", "final_overturns_provisional": "final",
    "conflict_resolved": "final",
    "provider_disagreement": "failure", "insufficient_context": "failure", "conflicting_context": "failure",
    "detector_unavailable": "failure", "detector_timeout": "failure",
    "conflicting_evidence": "conflict", "conflicting_final_verdicts": "hard_conflict",
    "victim_report": "assistance", "loss_claim_disputed": "disputed",
}
# needs_review reached from a scam signal (a provisional or final scam verdict, or an earlier disputed loss claim)
SCAM_SIGNAL_BASES = ("conflict", "hard_conflict", "disputed")


@dataclass(frozen=True)
class DetectorResult:
    kind: ResultKind
    seq: int
    source: str  # chat_fast | chat_final | recheck | call_decisions | call_batch | manual
    verdict: str = "unknown"  # scam | not_scam | unknown
    scam_type: str = "unknown"
    reason: str = ""  # failure detail: detector_unavailable | detector_timeout


@dataclass
class Plan:
    """What one input changes. Applied by the orchestrator only if the store commit succeeds."""
    changes: list[Change] = field(default_factory=list)
    updates: dict = field(default_factory=dict)  # non-dimension snapshot fields (victim, current_interaction, ...)
    fields: dict = field(default_factory=dict)  # other case columns (scam_type)
    basis: Optional[str] = None
    applied_seq: Optional[int] = None
    applied_kind: str = ""  # final | provisional: which applied sequence applied_seq advances
    discarded: str = ""  # reason code when the input was discarded


def resolve_detector(s: Snapshot, basis: str, applied_final: int, closed_seq: Optional[int],
                     r: DetectorResult, applied_provisional: int = 0) -> Plan:
    """applied_final / applied_provisional: the sequence numbers of the newest final and provisional results that
    changed the case (0 when none)."""
    if s.mode == "closed" and closed_seq is not None and r.seq > closed_seq:
        return Plan(discarded="closed")
    if s.review in ("confirmed_by_reviewer", "rejected_by_reviewer"):
        return Plan(discarded="reviewer_final")
    if s.victim:
        return Plan(discarded="assistance")
    newer = applied_final if r.kind == "final" else max(applied_final, applied_provisional)
    if r.seq < newer:
        return Plan(discarded="stale_result")
    if (r.kind == "final" and r.verdict == "not_scam" and s.fraud == "suspected" and basis == "provisional"
            and r.seq < applied_provisional):
        return Plan(discarded="older_than_provisional")  # it did not see the words the provisional scam judged
    if r.kind == "failure" or r.verdict not in ("scam", "not_scam"):
        return _failure(s, r)
    plan = _provisional(s, basis, r) if r.kind == "provisional" else _final(s, basis, r)
    if plan.changes or plan.fields or (plan.basis is not None and plan.basis != basis):
        plan.applied_seq, plan.applied_kind = r.seq, r.kind  # a no-op never advances the sequence
    return plan


def _failure(s: Snapshot, r: DetectorResult) -> Plan:
    reason = r.reason or "detector_unavailable"
    if reason in ("provider_disagreement", "conflicting_context", "insufficient_context"):
        if s.fraud == "unknown" or (s.fraud in ("suspected", "legitimate")
                                        and reason != "insufficient_context"):
            return Plan(changes=[Change("fraud", "needs_review", reason, f"inconclusive evidence ({r.source})")],
                        basis="failure", applied_seq=r.seq, applied_kind="final")
    if s.fraud != "unknown":
        return Plan()
    return Plan(changes=[Change("fraud", "needs_review", reason, f"no detector answered ({r.source})")],
                basis="failure")


def _scam_fields(r: DetectorResult) -> dict:
    return {"scam_type": r.scam_type} if r.scam_type and r.scam_type not in ("unknown", "not_a_scam") else {}


def _provisional(s: Snapshot, basis: str, r: DetectorResult) -> Plan:
    if r.verdict != "scam":
        return Plan()  # a provisional "safe" never declares a case legitimate
    if s.fraud == "unknown" or (s.fraud == "needs_review" and basis == "failure"):
        return Plan(changes=[Change("fraud", "suspected", "provisional_scam", f"provisional scam ({r.source})")],
                    basis="provisional", fields=_scam_fields(r))
    if s.fraud == "legitimate":
        return Plan(changes=[Change("fraud", "needs_review", "conflicting_evidence",
                                    f"provisional scam ({r.source}) contradicts a final legitimate verdict")],
                    basis="conflict")
    return Plan()


def _final(s: Snapshot, basis: str, r: DetectorResult) -> Plan:
    if r.verdict == "scam":
        if s.fraud == "suspected":
            return Plan(basis="final", fields=_scam_fields(r))
        if s.fraud == "needs_review" and basis == "hard_conflict":
            return Plan()
        reason = ("conflict_resolved" if s.fraud == "needs_review" and basis in ("conflict", "disputed")
                  else "detector_final_scam")
        return Plan(changes=[Change("fraud", "suspected", reason, f"final verdict scam ({r.source})")],
                    basis="final", fields=_scam_fields(r))
    if s.fraud == "suspected" and basis == "provisional":
        return Plan(changes=[Change("fraud", "legitimate", "final_overturns_provisional",
                                    f"final verdict not a scam ({r.source}) overturns a provisional scam")],
                    basis="final", fields={"scam_type": "unknown"})
    if s.fraud == "suspected":
        return Plan(changes=[Change("fraud", "needs_review", "conflicting_final_verdicts",
                                    f"final verdict not a scam ({r.source}) after a final scam verdict")],
                    basis="hard_conflict")
    if s.fraud == "unknown" or (s.fraud == "needs_review" and basis in ("failure", "disputed")):
        return Plan(changes=[Change("fraud", "legitimate", "detector_final_legit",
                                    f"final verdict not a scam ({r.source})")], basis="final")
    return Plan()


def resolve_review(s: Snapshot, decision: str, loss_claim_by_sender: bool = False) -> Plan:
    """A person's decision. not_scam is terminal for the conversation: the case closes.

    confirmed_scam on a victim report says the fraud the person reported is real: fraud confirmed, and the person
    stays a victim (assistance, no suspect fields, no persona). Only with loss_claim_by_sender (the reviewer found
    the loss claim was the sender's own trick) is the victim report cleared, so suspect fields, networks and the
    persona apply to the sender; that mode change is recorded with reason reviewer_loss_claim_by_sender."""
    from app.domain import REVIEW_DECISION_TO_STATE
    state = REVIEW_DECISION_TO_STATE[decision]
    plan = Plan(changes=[Change("review", state, "reviewer_" + decision, "human review")], basis=None)
    if decision == "confirmed_scam":
        clear = s.victim and loss_claim_by_sender
        why = ("a reviewer confirmed the scam and found the loss claim was the sender's own trick" if clear
               else "a reviewer confirmed the fraud the person reported; they stay a victim" if s.victim
               else "a reviewer confirmed the scam")
        plan.changes.append(Change("fraud", "confirmed", "reviewer_confirmed", why))
        plan.basis = "reviewer"
        if clear:  # the person who claimed a loss is the suspect after all: suspect fields and networks apply
            plan.updates["victim"] = False
            if s.assistance_kind:
                plan.updates["assistance_kind"] = ""
            if s.mode == "assistance":
                plan.changes.append(Change("mode", "neutral", "reviewer_loss_claim_by_sender",
                                           "the loss claim was the sender's own trick: not a victim report"))
    elif decision == "not_scam":
        plan.changes.append(Change("fraud", "legitimate", "reviewer_rejected", "a reviewer rejected the scam"))
        plan.changes.append(Change("mode", "closed", "reviewer_rejected", "a reviewer rejected the scam"))
        plan.basis = "reviewer"
        plan.fields["scam_type"] = "unknown"
    return plan


def scam_signal(s: Snapshot, basis: str) -> bool:
    """Whether the case already holds a fraud suspicion that a loss claim must not erase: suspected or confirmed
    fraud, or needs_review that came from a scam verdict (conflicting verdicts, an earlier disputed claim). A
    needs_review after a detector failure or a victim report is not one."""
    return s.fraud in ENGAGEABLE_FRAUD or (s.fraud == "needs_review" and basis in SCAM_SIGNAL_BASES)


def resolve_loss_dispute(s: Snapshot) -> Plan:
    """A sender already suspected of fraud claims a loss. The claim does not make them a victim (a scammer could
    switch off fraud handling with one line): suspected -> needs_review, so the persona pauses (the mode follows)
    and a detector final verdict or a reviewer decides. Confirmed fraud (a reviewer's decision) and an existing
    needs_review stay as they are."""
    if s.fraud != "suspected":
        return Plan()
    return Plan(changes=[Change("fraud", "needs_review", "loss_claim_disputed",
                                "the sender claims a loss while suspected of fraud; a final verdict or a reviewer "
                                "decides")], basis="disputed")


def resolve_assistance(s: Snapshot, kind: str = "reported_loss") -> Plan:
    """The protected sender may be asking for advice without reporting any completed loss."""
    why = {"reported_loss": "the person reports a loss", "help": "the person seeks assistance",
           "possible_loss": "the person is uncertain about a possible loss"}[kind]
    plan = Plan(changes=[Change("mode", "assistance", "victim_report", why)],
                updates={"victim": True, "assistance_kind": kind})
    if s.fraud == "suspected" or (kind == "possible_loss" and s.fraud in ("unknown", "legitimate")
                                  and s.review != "rejected_by_reviewer"):
        plan.changes.insert(0, Change("fraud", "needs_review", "victim_report", why))
        plan.basis = "assistance"
    return plan
