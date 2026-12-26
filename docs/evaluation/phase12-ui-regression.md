# Phase 12 browser regression handoff

The compiled dashboard from `6acc9d8` and again from `168ef8f` ran in local Chromium against FastAPI with synthetic cases and simulated providers. The release run completed six workflow groups with no recorded unexpected browser errors. The separate visitor run passed 14 groups, including all eight guided scenarios. [Frontend performance](frontend-performance.md) describes a separate comparison of two compiled snapshots.

## Workflow matrix

All ten paths passed. Each row describes a continuous browser journey. These workflow numbers group the evidence by user task and are independent of the runners' test counts.

| # | Workflow | Observed behavior and scope |
| --- | --- | --- |
| 1 | Dashboard discovery and filter return | A case arrived on the empty Cases screen. From Overview, the operator opened Cases and Export, filtered to HTTP API, inspected the checklist and followed its source. Back kept the filter pressed. Forward and reload restored the selected message. |
| 2 | Guided playground through report | Visitor C started, paused, advanced one message, resumed, opened the report and downloaded a PDF. Visitor N checked completion and report availability for every scenario. |
| 3 | Manual playground and reset | Visitor B submitted two messages, followed evidence, finished, viewed the report, downloaded PDF and CSV, then reset. The session and visible evidence were empty. The old case and its PDF returned 404. |
| 4 | Evidence verification, history and counts | Confirming INR 800 raised the confirmed count from zero to one. Replacing INR 600 with INR 800 reduced supported items from five to four. The history showed the replacement. After every edit, the displayed counts matched the case and current report. |
| 5 | Related evidence rejection | A related link opened the SMS source. Returning and rejecting the shared payment handle dropped supported items to three and raised excluded items to two. The related panel disappeared and the SMS case had zero related leads. |
| 6 | Corrected report, history and downloads | The operator opened previous versions, downloaded historical JSON v1, current JSON v4 and a PDF. The latest financial entries excluded INR 600 and the case retained INR 800. PDF validation checked its file signature only. |
| 7 | Assistance through report | A verification question followed by a reported payment reached the possible-harm view. Finishing and downloading JSON showed `recovery_assistance`, deterministic generation and no related leads. |
| 8 | Network interruption and recovery | Chromium went offline and back online. The live indicator returned and the transcript had the original number of unique message IDs. This path did not inject a missed server event during disconnection. |
| 9 | Mobile navigation through report and back | At 390 × 844, visitor M followed evidence to the source, took control, sent a message, finished and opened the report. Return to conversation restored the selected Chat tab and all message IDs in order. Both panels fit the viewport. |
| 10 | Keyboard review and focus restoration | From the adjacent rejection control, Tab reached Correct value. Enter opened the dialog with focus on Supported replacement. Tab reached Cancel. Escape closed the dialog, restored trigger focus and left the stored review count at zero. |

The three reviewed items each displayed one history entry. Other visitor checks covered pending reset, manual takeover with preserved evidence, transcript import and speaker order, legitimate communication, amount correction, simulated outage and recovery, reload without extra provider calls, and isolation between visitors.

## Layout and accessibility

The runner checked **13 screens at 10 CSS viewport sizes**. Overview, investigation, calls, SMS, Telegram, intelligence, networks, campaign, system, correction, playground, assistance and completed report each had zero document-level horizontal overflow after two animation frames.

| Viewports | Width × height in CSS pixels |
| --- | --- |
| Narrow | 320 × 640, 360 × 800, 390 × 844, 430 × 932 |
| Intermediate | 768 × 1024, 1024 × 768 |
| Wide | 1280 × 720, 1366 × 768, 1440 × 900, 1920 × 1080 |

The investigation also fit at 1152 × 720, 960 × 600 and 720 × 450. These approximate 125%, 150% and 200% zoom by reducing a 1440 × 900 CSS viewport. Actual browser zoom, text-only scaling and physical mobile devices were untested.

The initial visual review covered all desktop screens, selected tablet and mobile views, narrow intelligence, campaign and Telegram screens, the 320-pixel overview and the offline entry, job, report and mobile captures. The rerun also included visual checks of the reset screen and the mobile return to chat. The automated width check cannot detect overlapping controls, clipped content inside panels or obscured focus.

The release script requested reduced motion and used named regions, groups, buttons, labels and a dialog. It checked `aria-current`, `aria-pressed` and focus restoration. Component tests exercised keyboard activation of a transcript source and Enter and Shift+Enter in the composer. The keyboard test covered cancellation. Submitting a correction used pointer controls. Screen reader output, announcements, contrast ratios, focus order across every page, touch targets and other browser engines remain unverified.

## Evidence and reruns

The following paths identify local, ignored artifacts relative to the project root. The rerun commands below write to a separate directory. Compare `evidenceCounts` in the new matrix and the `reset` and `returnedToChat` fields in visitor results B and M.

| Evidence | What to verify |
| --- | --- |
| `out/phase13/168ef8f/build.log` | TypeScript and Vite completed, candidate assets matched, 41 tests passed. The integrated script runs separately. |
| `out/phase13/final-render/matrix.json` | Screen widths, zoom equivalents, six checkpoints, requests and errors. The same directory holds screenshots and downloaded files. |
| `out/phase13/final-browser/browser.json` and `out/phase13/integrated2.log` | Visitor A through N, guided outcomes, captures and simulated provider activity. |
| `out/phase13/168ef8f/smoke.log` | The anonymous root redirected, playground and readiness returned 200, voice returned 503, private diagnostics, cases and event stream returned 401. A synthetic investigation produced a deterministic report. |

Use a clean local environment with application and test dependencies, built dashboard assets, Node, Playwright Core and Chromium. If the browser toolchain lives outside the project, set `NODE_PATH` to its `node_modules` directory and `CHROMIUM_PATH` to the browser executable. Use fresh output directories. The [operator runner](../../scripts/browser_release.py) starts its own temporary loopback server and invokes [release.cjs](../../dashboard/tests/release.cjs).

```sh
PYTHON_DOTENV_DISABLED=1 python scripts/browser_release.py --out out/recheck/rendered
```

For the [standalone visitor run](../../dashboard/tests/phase6-integrated.cjs), start the [local fixture](../../scripts/playground_local.py) in one terminal. Run the Node command in another after startup. Stop the fixture when done.

```sh
python scripts/playground_local.py --port 8716
node dashboard/tests/phase6-integrated.cjs --url http://127.0.0.1:8716 --out out/recheck/browser
```

The fixture includes test controls and belongs on loopback only. These checks cover local browser behavior with synthetic data. Live model quality, channel delivery, deployed infrastructure and production performance remain outside their scope.
## Screen matrix

The three width columns refer to the whole narrow, intermediate and wide groups defined above. A pass means the measured document fitted at each width in that group. It does not claim a separate manual journey at every width. Backend results use the local application with synthetic inputs. The image column gives the filename inside `out/phase13/final-render/`. The same screen also has 320, 390 and 768 captures. The pre-refresh operator captures in `out/phase11/before/` used a separate synthetic fixture.

| Screen and task | Existing behavior | Updated presentation | Wide | Intermediate | Narrow | Keyboard | Backend | Image | Outstanding check |
|---|---|---|---|---|---|---|---|---|---|
| Overview, check live activity | Channel totals and activity graph | Grouped status counts, live cases and direct playground entry | Passed | Passed | Passed | Not tested separately | Passed | overview-1440.png | Screen reader |
| Cases, follow a source | List and selected case | Highlight, intent, next action and collapsible objectives | Passed | Passed | Passed | Partial, dialog path | Passed | investigation-1440.png | Physical mobile |
| Voice, inspect call | Playback and transcript status | Channel-specific state and captions | Passed | Passed | Passed | Not tested separately | Passed | calls-1440.png | Live call |
| SMS, inspect incoming text | Conversation and receipts | Channel navigation, readable bubbles and status | Passed | Passed | Passed | Not tested separately | Passed | sms-1440.png | Carrier delivery |
| Telegram, read messages | Private text conversation | Same conversation layout and channel labels | Passed | Passed | Passed | Not tested separately | Passed | telegram-1440.png | Bot delivery |
| Intelligence, follow provenance | Observations and sources | Review state and source navigation | Passed | Passed | Passed | Not tested separately | Passed | intelligence-1440.png | Screen reader |
| Network leads, inspect relationships | Linked identifiers | Reasons and related case links | Passed | Passed | Passed | Not tested separately | Passed | networks-1440.png | Larger live groups |
| Campaign, inspect grouping | Script matches | Distinct script and identifier context | Passed | Passed | Passed | Not tested separately | Passed | campaign-1440.png | Larger live groups |
| System, inspect provider state | Health details | Passive health separate from configuration | Passed | Passed | Passed | Not tested separately | Passed | system-1440.png | Live inference |
| Correction, cancel or submit | Replacement and review state | Labeled choice, history and focus restoration | Passed | Passed | Passed | Passed | Passed | correction-1440.png | Screen reader |
| Playground, select scenario | Guided and manual modes | Visible isolation, guided choices and history | Passed | Passed | Passed | Not tested separately | Passed | playground-1440.png | Actual browser zoom |
| Assistance, review guidance | Protective conversation | Guidance beside source-backed objectives | Passed | Passed | Passed | Not tested separately | Passed | assistance-1440.png | Broader language coverage |
| Completed simulation, download | Report and export | Report summary, formats and return to chat | Passed | Passed | Passed | Not tested separately | Passed | completed-1440.png | Physical mobile |

Additional states include `empty.png`, `error.png`, `offline.png`, `history.png`, `source.png`, `related.png`, `report.png` and `versions.png`. Access denials were tested through the HTTP boundary. A complete keyboard-only journey on every page and a formal contrast or assistive technology audit remain untested.
