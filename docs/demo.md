# ScamBait AI | Three fictional investigations

The local recording runs 2 minutes 3 seconds and includes an English voice track and captions. Public hosting is pending. The following steps work independently of that recording.

Two fictional senders reuse the same payment address in a job offer and an account warning. A third person describes a loss and asks for help. Watch which messages become evidence, why two investigations are linked and how the response changes for the person seeking help.

This is a real recording of the local Playground with **Simulation mode** visible. The app used deterministic rules, fictional inputs and temporary storage. No external model, payment service or messaging channel was connected. No complaint was sent. The voice is synthesized locally. The pointer, click indicators, chapter labels and captions are presentation aids.

## Reproduce the demonstration

Open **/playground** in a fresh browser session on the offline demo. Keep the same tab and session throughout. Use the three fictional messages below exactly as written. Leave the example link as plain text. Case IDs, timestamps and message numbers will vary.

For a local build with dependencies installed, run `npm run build` in `dashboard/`. From the project root, use the project Python environment to run the following command on an available loopback port.

```sh
env -i PATH="$PATH" HOME=/tmp LANG=en_US.UTF-8 \
  PYTHON_DOTENV_DISABLED=1 APP_MODE=synthetic_demo OFFLINE_DEMO=1 DB_PATH=:memory: \
  python -m uvicorn app.main:app --host 127.0.0.1 --port 18735 --workers 1
```

Visit [the local Playground](http://127.0.0.1:18735/playground). The in-memory demo starts with no case data and needs no provider credentials.

### 0:11 · Start a manual investigation

1. Choose **Interactive chat**. In the incoming message box, paste this fictional recruiting request and select **Send**.

   ```text
   Pay a refundable registration fee of ₹749 at https://desk.invalid/pay to secure your remote job now.
   ```

2. Expect **Suspicious activity** and **Suspected fraud attempt**. Expand **Investigation checklist** in the Evidence panel to see which objectives have supporting messages. Collapse it again.
3. Scroll to **Evidence**. Check that the amount is **INR 749** and the link is `https://desk.invalid/pay`. Select the **Message** reference in the Link card to highlight the original request, then select **Return to evidence**.
4. Select **Confirm evidence** on the Link card and expand **Review history**. The item should say **Reviewed**. The fraud assessment remains provisional.
5. Select **Finish investigation**, then **View report**. Check the summary and **Evidence at generation**. Expect two supported observations with one confirmed by a reviewer. Select **Download PDF**. The report also offers CSV and JSON.

### 1:11 · Find a connection across cases

1. Select **New investigation**, then **Interactive chat**. Send the following warning.

   ```text
   Your account will be blocked today. Update KYC and pay ₹150 at https://desk.invalid/pay immediately.
   ```

2. Scroll to the bottom of **Evidence**. The demand has changed to **INR 150**. Under **Related investigations**, expect a **Shared identifier** with the field **url**. The first case appears as a related investigation because the link matches.
3. Select **This source** and **Return to evidence**. The shared address is a review lead. It cannot establish who sent either message. Leave the second case open.

### 1:32 · Check the assistance response

1. Choose **New investigation**, then **Interactive chat**. Send this request for help.

   ```text
   I paid ₹749 for a job offer. Now they are asking for more. What should I do?
   ```

2. Expect **Assistance required**. The reply should give protective guidance. In the Evidence panel, verify that no suspect identifiers or related leads are attributed to this person.
3. Select **Finish investigation** and **View report**. Read how the report describes the claimed loss. There was no independent verification of a transaction.
4. Select **History**. Expect three investigations in the session. The first and third should be complete. The second should remain active. Session history is temporary, so download reports before clearing the session or stopping the offline server.

## Timed narration

| Time | On screen | Narration |
| --- | --- | --- |
| 0:00 | Offline demo | This is ScamBait AI in simulation mode. All three conversations are fictional. |
| 0:05 | Offline demo | Local rules run the investigation. No model provider or messaging service is connected. |
| 0:11 | Job offer | I’ll start an interactive chat and write a message as a recruiter. |
| 0:16 | Job offer | The recruiter wants a refundable fee of 749 rupees and sends a payment link. |
| 0:22 | Job offer | ScamBait flags suspicious activity and asks for context. The assessment is provisional. |
| 0:29 | Job offer | The checklist separates what the messages establish from questions that still need review. |
| 0:35 | Evidence review | Under Evidence, the amount and link both point back to the sender’s message. |
| 0:40 | Evidence review | Selecting the reference highlights the original request in the transcript. |
| 0:45 | Evidence review | I can confirm that the link appeared in the message. The sender’s identity remains unverified. |
| 0:51 | Case report | I’ll finish this investigation and open its report. |
| 0:56 | Case report | The report gives a summary, the assessment and suggested next steps. |
| 1:01 | Case report | One of the two observations has been confirmed by a reviewer. |
| 1:05 | Case report | I’ll download the PDF. The same case is also available in two structured formats. |
| 1:11 | Related cases | In another chat, a different sender threatens to block an account. |
| 1:16 | Related cases | The fee changes to 150 rupees. Notice the payment link. |
| 1:21 | Related cases | Under Related investigations, the app connects both cases through that exact web address. |
| 1:27 | Related cases | This is a lead for human review. Anyone could reuse an address. |
| 1:32 | Assistance | Now a third person says they’ve already paid and asks for help. |
| 1:37 | Assistance | ScamBait switches to assistance. Its reply shows reporting options and suggests contacting the bank. |
| 1:44 | Assistance | Even though the same amount appears again, this person stays out of suspect evidence. |
| 1:49 | Assistance | The report records what the person said about the loss. The payment is still unverified. |
| 1:55 | Session history | Session history keeps the three investigations separate. You can reopen any of them to review the sources. |
## Rehearsal and fallback

* Use a new browser profile, a clean offline server and one tab. Check for the simulation banner. Hide browser notifications and leave the system clock and session history intact.
* Check PDF and JSON downloads in advance. Keep a local copy of the fictional PDF. The video uses an earlier build of the same offline workflow. Later releases corrected reviewer attribution in exports and refined how indirect requests are recognized.
* To demonstrate **rejection** after the narrated sequence, return to the second case in History. Open the shared URL's source and reject the observation as a simulated review decision. Check that the shared-identifier lead disappears. Reopen the first case and check its report. During local verification the first report was outdated after linking. After rejection the lead disappeared from both cases and the first report became available as version 3. Timing may affect intermediate versions. If separate script evidence remains, inspect its reason independently. The integrated operator test uses a shared fictional payment handle and verifies removal in both cases.
* If manual entry fails during a presentation, start the guided job scenario and advance it one message at a time. If the service is unavailable, play the saved rehearsal or open the downloaded PDF and [screenshots](images/demo/). Identify them as an earlier recording or export.
* Close with "The reviewer can trace the decision back to the message, correct it and see what changed." When recording an extra review step, shorten the earlier walkthrough and verify the final duration stays below three minutes.
