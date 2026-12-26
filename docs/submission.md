# ScamBait AI | Open Innovation submission draft

Cosmicraft Labs lists a 30-hour development and submission window ending **27 December 2026 at 8 pm IST**. The [official Unstop listing](https://unstop.com/hackathons/ai-agent-hackathon-2026-cosmicraft-labs-1852831) calls for a public source repository and README, a working deployment and a public demonstration video of at most three minutes. The public page showed registration closed. The authenticated form, field lengths, team eligibility and declarations remain unverified. The alternatives below are working copy. Use the form's actual limits before submitting.

**Provenance.** ScamBait AI builds on a pre-existing application. The [migration record](../MIGRATION.md) and commit history distinguish the imported code from later work. Do not present all of it as built during the event. Check eligibility for a project with an existing foundation before accepting any declaration.

## Project title

ScamBait AI

**One line**

ScamBait AI helps investigators tell a suspicious demand from a request for help and trace each finding to the conversation that supports it.

**Short description**

Suspicious calls and messages often arrive in fragments. ScamBait AI follows the conversation, distinguishes a direct demand from a report, and gives protective guidance when someone asks for help. Reviewers can inspect the original message, correct an amount, and see how that correction changes related cases and reports.

**Project description**

A job offer asks for a registration fee. A second message threatens account closure and uses the same link. A third person quotes the offer and asks how to recover a payment. ScamBait AI treats these as separate conversations. It reassesses intent as each participant adds context and keeps a checklist of what the evidence supports. A reviewer can follow a link back to the message, reject an extraction and inspect the resulting report revision. The same investigation logic handles incoming calls, SMS, Telegram text and an isolated playground. The offline demonstration uses fictional inputs and deterministic responses.

**Detailed description**

A message asking for money can be a demand, a quote or a plea for help. Reviewing a single line in isolation risks confusing the person reporting a scam with the person behind it. The problem grows when instructions arrive in fragments or a recorded greeting hands the conversation to a human.

ScamBait AI keeps each conversation separate and reassesses the speaker's purpose as new information arrives. In provider-backed mode, it combines contextual model assessments with application rules for consent, uncertainty, human review and termination. People reporting harm receive protective guidance. A checklist shows what the conversation supports, what remains uncertain and which action is permitted.

Reviewers can inspect a proposed amount or payment address in the source message. When two cases share an eligible identifier, the interface shows the reason for the connection. If a reviewer rejects the only shared observation, the link disappears. The report updates while earlier versions remain available. A claimed payment stays distinct from an independently verified transaction.

The playground demonstrates this process with fictional conversations and local decisions. It shares the investigation code used by the voice and text adapters. The prototype supports English, Hindi and mixed-language messages, with measurable gaps in indirect speech, recovery requests and changing speaker roles. It is designed to help a person review evidence and respond consistently. It cannot verify account ownership, guarantee financial recovery or file an official complaint.

## Supporting fields

| Field | Suggested answer |
|---|---|
| Problem | Suspicious instructions, forwarded accounts and requests for assistance can use identical words. Fragmented records make it hard to check what actually happened. |
| Solution | Keep a source-linked case for each conversation. Reassess the speaker, show open questions, and propagate reviewed evidence into relationships and reports. |
| Agent behavior | Read bounded context, reconsider intent, evaluate risk and select a permitted response. Respect consent and human decisions. Stop when appropriate and prepare a reviewable report. |
| Architecture | One FastAPI worker serves a React dashboard, processes channel events and commits decisions to SQLite. Server-sent events refresh the interface. Voice media uses a separate WebSocket. |
| Stack | Python, FastAPI, SQLite, React, TypeScript, Vite, Tailwind, Twilio and Telegram text. Provider-backed configurations use Cerebras and OpenAI. |
| Practical use | A support team can triage a forwarded request. A fraud analyst can inspect repeated payment instructions. Trainers can rehearse the difference in the synthetic playground. |
| Differentiation | A reviewer can see which exact message created a link and how removing that observation changes the current case, the related case and their reports. Similar language alone cannot establish identity. |
| Challenges | Keeping speaker changes separate from intent, preventing stale replies after withdrawal, distinguishing demands from losses and maintaining report versions after a correction. |
| Evidence | In a controlled replay, 240 adapter runs represented 60 unique scenarios. All 240 reports agreed with their own case snapshots. The four channels agreed on report facts for 59 scenarios. See [methods and limitations](evaluation/intent-and-checklist-results.md). |
| Limits | The recording uses local rules. No live model quality, external delivery, production scale or verified financial impact is claimed. Public access is pending. |
| Improvements | Improve indirect and mixed-language attribution, distinguish claimed refunds from losses, verify with bounded provider trials and test accessibility with assistive technology. |

## Recording and links

Use the [timed narration, exact inputs and fallback sequence](demo.md). The local recording is about 2 minutes 3 seconds. Its simulated mode must remain visible. If judges require a live model demonstration, obtain explicit budget approval and record a bounded provider-backed run before publication.

| Submission item | Current result | Required check |
|---|---|---|
| [Source](https://github.com/diyaavirmani/scam-bait-ai) and [README](../README.md) | Private. Public access blocked. | Resolve historical image privacy and reuse permissions, then obtain explicit visibility approval. Check anonymously. |
| [Architecture](architecture.md) and [evaluation](evaluation/phase13-summary.md) | Available within the repository | Verify relative links from the public README after publication. |
| Application and playground | No public URL available | Authorize isolated hosting, run the [deployment checks](operations.md) and open the root and playground in a fresh browser. |
| Video | Local narrated MP4 and captions only | Approve hosting. Verify signed-out playback, duration, readable text and sound. |
| Unstop | No submission made | Check the team's authenticated form and all declarations. Paste verified public links only after approval. |

Suggested GitHub About text is "Investigate suspicious calls and messages with context-aware assistance, source-linked evidence, human review and versioned reports." Suggested topics include `ai-agent`, `fraud-detection`, `fastapi`, `react`, `twilio` and `telegram-bot`.

## Judging readiness

| Published criterion | What can be demonstrated | Remaining gap |
|---|---|---|
| Idea, development and feasibility (40%) | One case pipeline, protected assistance, source review, relationship changes and reproducible exports | Intent and checklist gaps, unverified live AI and eligibility of prior work |
| UI/UX (25%) | Ten local browser journeys, mobile controls and keyboard review | Assistive technology and physical devices remain untested |
| Deployment and implementation (15%) | Working local application with an isolated hosting configuration | Public hosting and smoke testing remain blocked |
| Explanation and presentation (10%) | README, diagrams, timed walkthrough and narrated recording | Public video link pending |
| Quiz (10%) | Participant activity | Outside engineering verification |
