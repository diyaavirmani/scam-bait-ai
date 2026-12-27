# How an investigation works

[Configuration](configuration.md) · [API](api.md) · [Operations](operations.md)

One FastAPI worker serves the public information site and the operator dashboard. [Runtime](../app/runtime.py) owns the SQLite connection, event bus and optional model clients. Case locks, active calls, pending reports and stream subscribers live in that process. Restarting loses those in-memory objects. A file-backed database can recover committed records.

The public site does not open the case store or an event stream in the browser. It receives only explicitly published service destinations in server-rendered attributes. The telephone and SMS links hand control to a device application. The Telegram link opens the configured bot. A phone click cannot prove that a call started or identify a caller. Only authenticated operators can see real transcripts. Browser requests never select a call by a guessed number.

## From a message to a decision

The `scammer` role in the stored transcript means the incoming speaker. The label alone says nothing about fraud. [Sender intent](../app/orchestrator/intent.py), automation, commercial purpose, fraud assessment, conversation mode and delivery each answer a different question.

```mermaid
flowchart TD
    A["Incoming turn"] --> B["Mask known secrets and commit message"]
    B --> C{"Stop or goodbye?"}
    C -->|Yes| D["Close and suppress pending replies"]
    C -->|No| E["Assess sender intent and interaction"]
    E --> F{"Request for help or a reported incident?"}
    F -->|Protected| G["Give guidance and pause suspect attribution"]
    F -->|Disputed loss claim| H["Give guidance and hold for review"]
    F -->|No| I{"Offline demo?"}
    I -->|Yes| J["Use sender intent and local rules"]
    I -->|No| K["Run primary check and conditional second opinion"]
    J --> L["Resolve against committed state and human review"]
    K --> L
    H --> L
    L --> M["Commit changes with reasons and revisions"]
    M --> N["Observe automation or select a guarded reply"]
    N --> O["Record delivery separately"]
```

The [orchestrator](../app/orchestrator/__init__.py) rechecks pending replies before delivery. A later request for help can supersede a reply already being prepared. The [resolver](../app/orchestrator/policy.py) discards stale results and respects final human decisions. A person who asks whether a quoted demand is genuine can receive guidance without being treated as the author of the demand.

* **Offline demo.** The [detector](../app/detection/ensemble.py) combines sender intent, prefilter features and context. It can flag a direct demand, recognize a routine transaction or abstain. It produces no provider scores. Replies use local fallback lines and the usual safety checks.
* **Provider-backed text.** Cerebras supplies the primary assessment. Sensitive or ambiguous input can trigger OpenAI Decisions. Strong disagreements and insufficient evidence can leave a case in `needs_review`. Model scores are uncalibrated. The synthetic persona is restricted to demo mode.
* **Other inputs.** Calls have a separate stream and playback lifecycle. Imported turns preserve the supplied order and make no outbound reply. An imported timestamp or assistant message cannot establish delivery.

## Evidence and related cases

```mermaid
flowchart TD
    A["Sender messages"] --> B["Extract and validate candidate values"]
    B --> C{"Supported by a sender message?"}
    C -->|No| D["Keep as unverified"]
    C -->|Yes| E["Record source, role and normalized value"]
    E --> F["Apply corrections and item reviews"]
    F --> G{"Eligible value and suspect case?"}
    G -->|No| H["Exclude from suspect fields and exact links"]
    G -->|Yes| I["Compare eligible identifiers in scope"]
    I --> J["Exact network or indirect connection"]
    A --> K["Compare similar sender scripts in scope"]
    K --> L["Similarity lead"]
    J --> M["Related cases with source references"]
    L --> M
```

[Evidence records](../app/evidence.py) distinguish a requested amount from a reported payment and preserve corrections. A reviewer can replace an observation only with another supported value from that investigation. A case review changes the assessment. An item review changes how one observation is used.

[Exact networks](../app/networks.py) join eligible suspected or confirmed cases through shared identifiers. A name, amount or IFSC code alone cannot join cases. [Related cases](../app/related.py) also compare sender wording independently. A repeated script can suggest a lead without establishing a shared sender. Synthetic and real records are separated for matching. Internal fixture comparisons stay within their authenticated session. [Campaign groups](../app/campaigns.py) exclude internal test cases and never decide fraud.

## Report lifecycle

```mermaid
flowchart TD
    A["Case closes or operator requests a report"] --> B["Read committed inputs and compute revision"]
    B --> C["Build checklist, financial context and related leads"]
    C --> D{"Local report required?"}
    D -->|Yes| E["Generate deterministic text"]
    D -->|No| F["Request and validate model text"]
    F -->|Supported| G{"Inputs still current?"}
    F -->|Eligible fallback| E
    F -->|Retry needed| H["Record failure or outdated status"]
    E --> G
    G -->|Yes| I["Save a new version and file hash"]
    G -->|No| H
    I --> J["Expose the current report and version history"]
    J -->|Material change| K["Recheck affected closed cases"]
    K --> B
    H -->|Retry| B
```

The [report writer](../app/report/__init__.py) keeps deterministic facts separate from generated prose. Offline reports and automatic [refreshes](../app/report/refresh.py) use local data. With providers enabled, a primary outage or timeout can trigger a secondary report request. File failures remain visible. The [revision check](../app/report/state.py) accounts for transcript changes, reviews and related cases. An old version remains historical when its inputs change.

A case can close before its report is ready. Read `report_state.status` before downloading. The [exporter](../app/web/export.py) binds files to a case revision. Hashes let a reviewer compare files with a manifest. They cannot establish the truth of a claim. The application does not submit complaints automatically.
