# Investigation playground

Starting revision bfa6eaa. Open /playground on the same server as the dashboard. A browser session owns its synthetic cases. An operator token must be configured on the server. Visitors do not receive that token. The session cookie, request IDs, same-origin checks, session limits, reset and expiry protect the visitor workspace. Training reuse and operational transport dispatch are excluded. No change to the provider hierarchy.

Guided steps supply only the next synthetic sender line. Free text takes over the same case. Both use handle_message. A final guided step or visitor finish closes through the orchestrator. Imported text follows the existing non-dispatching transcript analysis path. The activity view reads persisted messages, decisions, evidence and report state. The visitor event feed invalidates those snapshots. Downloads use the existing masked export path.

## Reproduce

Run the ordinary backend suite and dashboard build. With Playwright Core and a Chromium executable available to Node, run the following commands from the repository in separate terminals.

```sh
python scripts/playground_local.py --port 18718
node dashboard/tests/phase6-integrated.cjs --url http://127.0.0.1:18718 --out out/phase6/browser
python -m pytest -q -s tests/test_phase6_parity.py
```

The loopback harness uses an ephemeral database, local provider doubles and an outbound socket prohibition. It is a test server only. The 40 browser checks and 14 integrated journeys passed, including import, guided play, manual takeover, provider degradation, refresh, pending reset, mobile, visitor isolation and six scenario reports. The generated browser.json and 16 screenshots remain local.

The 24 matched conversations agreed across all four text paths. Voice used stable caller transcripts without audio. After disconnect, 23 of 24 matched the text assessment. The disagreement fixture reflects batch handling on voice. The scripted local estimate can misclassify even a KYC example. These are routing tests, not live AI quality measurements.
