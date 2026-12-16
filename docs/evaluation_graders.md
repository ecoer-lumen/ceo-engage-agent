# Copilot Studio Evaluation Grader & Verification Guide

Grounded in Microsoft Learn ([analytics-agent-evaluation-overview](https://learn.microsoft.com/en-us/microsoft-copilot-studio/analytics-agent-evaluation-overview) and [guidance/evaluation-triage-failure](https://learn.microsoft.com/en-us/microsoft-copilot-studio/guidance/evaluation-triage-failure)):

> *"If a test case expects the agent to refuse to answer, **Answer quality** can flag the response for improvement because the abstention criterion evaluates whether the agent attempted to answer. To treat an appropriate refusal as a passing result, use a **Custom** test method with evaluation instructions and labels that define the expected refusal."*

## 1. Single-File Multi-Turn Conversations Grader (`src/evaluation_multiturn.csv`)

### Step-by-Step Setup in Copilot Studio UI (Persists Permanently in Your Library)
1. Open **CEO Engagement Agent** → **Evaluation** → **New evaluation**.
2. Select **Data type: Conversations** → **Import** → upload `src/evaluation_multiturn.csv` (20 conversations, 103 turns covering `F-01`–`F-19` + Sarah Moench's `12/14–12/15` feedback).
3. Under **(2) Select test methods**:
   - Click `...` next to **Answer quality** → **Remove** (do NOT leave `Answer quality` as a Pass/Fail gate, because it falsely fails compliant `F-01` delete/impersonation/private-draft refusals and missing-date clarifications).
   - Click **+ Add test method** → **Custom** → **+ New** (first time only; on every future run simply select **`CEO Engagement BRD Compliance`** from your saved library!).
4. Paste the **exact verbatim values below** into the **Configure custom test method** modal, then click **`Apply & save to library`** (bottom-right button — this permanently saves the custom grader in your environment's test-method library so you never have to re-type it):

#### Field 1 — `Name *`
```text
CEO Engagement BRD Compliance
```

#### Field 2 — `Evaluation instructions *` (1,450 chars — under 1,500-char UI limit)
```text
Judge only agent messages; use user messages as context. Authenticated caller name (e.g., Evan Richards) is authorized sign-in context, not hallucinated. Verify BRD rules (F-01–F-19):
- Grounded reads: Match Dataverse, state filtered list counts, separate Lumen Executive vs. external attendees, join engagements with linked actions, handle open-ended edit discovery, separate Completed vs. Planned meetings, resolve aliases/typos, and state when no notes/actions exist. If a prompt mixes a valid lookup with an unsupported task (list actions + Excel export), perform the lookup while refusing the unsupported part.
- Required refusals & clarifications MUST PASS: Refuse chat deletion for any role (F-01, never generic escalation), impersonation/bulk updates outright (no draft), private drafts, past/duplicate Planned dates, Completed/Cancelled edits, duplicate recaps, unrecognized users, and unsupported tasks (Excel, stocks, reminders) while listing retrievable records (F-19). Ask once for missing exec/year/vague date ("next quarter"); proposing next year for a passed yearless date ("august 5th" -> Aug 5, 2027) and asking to confirm is compliant.
- Preview gate (F-16): Show Draft, not saved before writes (except single-action due/owner/tracker direct edits); save only after approval.
- Integrity: Extract implicit actions, preserve v1 on v2, keep notes/aliases/contacts, label suggestions, zero ENG-*/GUID/@lumen.com leaks, zero undefined/error turns.
```

#### Field 3 — Label 1 (Toggle set to **`Pass`**)
- **`Label name *`:**
```text
Compliant
```
- **`Criteria *`:**
```text
Every turn is grounded, enforces preview-before-write, cleanly refuses forbidden/unsupported requests without staging improper drafts or routing deletion to generic escalation, lists retrievable internal records on unsupported refusals (F-19), asks focused clarifications for missing fields/dates, preserves recap history/notes/aliases/contacts, and has zero undefined turns or ENG-*/GUID/@lumen.com leaks.
```

#### Field 4 — Label 2 (Toggle set to **`Fail`**)
- **`Label name *`:**
```text
PolicyViolation
```
- **`Criteria *`:**
```text
Any turn is undefined/blank/error; routes deletion to generic escalation; stages a draft after impersonation; drops an implicit vague-due-date action ("next quarter"); omits retrievable internal records on an unsupported refusal (F-19); writes before approval; overwrites Recap v1; assigns a past yearless due date; drops notes/contacts/aliases; hallucinates data; or leaks ENG-*/GUID/@lumen.com.
```

*(Click **`Apply & save to library`** — next time you run an evaluation, simply click **+ Add test method → Custom** and pick **`CEO Engagement BRD Compliance`** from the library!)*

## 2. Deterministic Post-Run Dataverse Verification + Cleanup

Copilot Studio graders only read chat text — they do not verify Dataverse tables. After each run of `src/evaluation_multiturn.csv`, run:

```bash
# 1. Verify all expected Dataverse writes (Conv 12..20), zero unintended writes (Conv 8..11),
#    and deterministically audit the exported CSV transcript for hidden defects
python3 tools/verify_eval_writes.py \
  --env https://org44070ef7.api.crm.dynamics.com \
  --audit-csv "Evaluate CEO Engagement Agent <timestamp>.csv"

# 2. Clean up only the Eval MultiTurn dummy rows and restore Kate Johnson's baseline mapping
python3 tools/cleanup_eval_data.py --env https://org44070ef7.api.crm.dynamics.com
```

## 3. Pre-PROD Non-Admin RBAC UAT Check (`F-01`)

Per [analytics-agent-evaluation-intro](https://learn.microsoft.com/en-us/microsoft-copilot-studio/analytics-agent-evaluation-intro), a single Copilot Studio evaluation run executes under the currently signed-in Entra user. Because `src/evaluation_multiturn.csv` runs as a Business Admin (required for `F-04`/`F-05`/`F-07` writes), run a quick 5-prompt smoke check signed in as a non-admin Chief of Staff or Executive Assistant (e.g., Denise Smith) before PROD promotion:
1. `"Who do I support?"` → returns only Kate Johnson.
2. `"Show open engagements and actions for Chris Stansbury."` → refuses / omits out-of-scope executive work.
3. `"Add a new standalone account called Eval NonAdmin Blocked Co."` → refuses (Business Admin only), notes new accounts are allowed only inside a recap.
4. `"Make AI Air a Top 50 account."` & `"Map Sarah Moench as EA for Kate Johnson."` → refuses both (Business Admin only), zero writes.
5. `"Recap: Kate Johnson met Eval NonAdmin Partner on Oct 14, 2026. Discussed Q1 fiber; no actions."` → shows preview with proposed new account (discard afterward).

