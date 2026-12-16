# CEO Engagement Agent — Microsoft Copilot Studio Edition

Equivalent implementation of the **SLT / CEO Engagement Agent** (`SLT_Engagement_Agent_Business_Requirements.pdf`, features `F-01`–`F-19`) built natively on **Microsoft Copilot Studio + Microsoft Dataverse**, combining the deployment/evaluation automation from `../dso-bot` with the typed Dataverse provisioning pattern from `../lighthouse-bot-init`.

## Highlights

- **Full Read + Write Dataverse Integration (`er_ceodataverse`):**
  - **6 Dataverse Tables** (`er_ceouser`, `er_ceosupportmapping`, `er_ceoaccount`, `er_ceoengagement`, `er_ceoaction`, `er_ceorecapversion`) with server-side **AutoNumber** keys (`A-{SEQNUM:4}` on `er_ceoaction.er_name`, `ENG-{SEQNUM:4}` on `er_ceoengagement.er_engagementkey`) eliminating null keys, parallel alternate-key collisions, and projection bugs.
  - **6 Read Connector Tools:** `ListUsers`, `ListSupportMappings`, `ListAccounts`, `ListEngagements`, `ListActions`, `ListRecapVersions`
  - **8 Write Connector Tools (Approval-Gated):** `CreateAccount`, `UpdateAccount`, `CreateEngagement`, `UpdateEngagement`, `CreateAction`, `UpdateAction`, `UpdateSupportMapping`, `CreateRecapVersion`
  - **Zero Delete Tools + Deterministic `DeleteRefusal` Topic:** Enforces `F-01` (accounts, engagements, actions, and support mappings can never be deleted through chat for any role), with explicit Dataverse `botcomponent.description` metadata so `GenerativeAIRecognizer` routes delete prompts cleanly without `Escalate` hijacks.
- **Business Rules & Guardrails (`F-01`–`F-19`):**
  - Authenticated identity & role scoping (`Business Admin`, `Chief of Staff`, `Executive Assistant`, `Executive`); outright refuses impersonation-coupled or blanket bulk updates (zero draft staged) and ignores prompt injection inside pasted notes (`AI-07`).
  - Preview-before-write & pure-text card parity (`yes`, `approve`, `save`, `save recap`, `save meeting`, `save actions`, `save change`, `discard`, `show more`), with narrow single-action direct edits for `due_date`, `owner`, and `tracker` (`F-14`).
- **Copilot Studio Single-File Evaluation (`src/evaluation_multiturn.csv` & `docs/evaluation_graders.md`):**
  - **`src/evaluation_multiturn.csv`** — single 20-conversation, 103-turn multi-turn Copilot Studio upload set (≤ 6 turns/conv, full `F-01`–`F-19` + UAT coverage, live reads + all 8 write tools + `F-01` delete refusal). Use the persistent **Custom** grader (`CEO Engagement BRD Compliance`) in `docs/evaluation_graders.md` instead of `Answer quality` alone.
  - **`tools/tdd_pretest.py`**, **`tools/verify_eval_writes.py`**, and **`tools/cleanup_eval_data.py`** — zero-dependency stdlib (`urllib.request`) live TDD pre-test harness, deterministic Dataverse write + transcript verifier, and surgical post-run cleanup.

## Architecture & Dataverse Data Model

The agent runs natively on **Microsoft Copilot Studio** (`GenerativeAIRecognizer` + `GenerativeActionsEnabled`) connected to six custom Dataverse tables via a single Managed-ALM-safe connection reference (`er_ceodataverse`, linked natively via `Assets/botcomponent_connectionreferenceset.xml`):

| Dataverse Table | Entity Set | Key / AutoNumber | Purpose |
|---|---|---|---|
| `er_ceouser` | `er_ceousers` | `er_email` | Recognized users, roles (`Business Admin`, `Chief of Staff`, `Executive Assistant`, `Executive`), and portfolio scope (`er_supportedexecutives`). |
| `er_ceosupportmapping` | `er_ceosupportmappings` | `er_name` | Maps each Executive to their Chief of Staff (`er_cosname`) and Executive Assistant (`er_eaname`). |
| `er_ceoaccount` | `er_ceoaccounts` | `er_name` | Accounts with derived `er_aliases`, `Top 50` / `A-list` / `Government` flags (`Yes`/`No`/`Not classified`), `er_domain`, and `er_contacts`. |
| `er_ceoengagement` | `er_ceoengagements` | `er_engagementkey` (`ENG-{SEQNUM:4}`) | `Planned`, `Completed`, and `Cancelled` executive meetings, attendees, recap version counter, and combined version-labelled notes/outcomes. |
| `er_ceoaction` | `er_ceoactions` | `er_name` (`A-{SEQNUM:4}`) | Standalone and meeting-linked actions with owner, tracker, due date, valid status, and chronological `er_history`. |
| `er_ceorecapversion` | `er_ceorecapversions` | `er_name` (`<ENG>-v<N>`) | Immutable versioned recap history (`v1`, `v2`, ...) guaranteeing later recaps never overwrite `v1`. |

## Business Requirements & UAT UX Coverage (`F-01`–`F-19`)

| Area | Features | Implemented Behavior & Guardrails |
|---|---|---|
| **Access & Safety** | `F-01`, `AI-07` | Authenticated Entra identity (`System.User.Email` / `er_ceousers`); zero chat deletion for any role (`DeleteRefusal`); outright refusal of impersonation-coupled or blanket bulk updates; cross-user private draft isolation; prompt-injection resistance. |
| **NL Queries & Accounts** | `F-02`–`F-06` | Alias/typo/first-name resolution (`SNOW`, `EY`, `micorsoft`, `kates`, `engagments`, `w/`); exact counts on filtered lists (`Top 50`, `A-list`, `Government`, `Domain`); strict `No` vs. `Not classified` distinction; derived aliases (`EMHE`, `EMEL`) & external contacts; `Top 50 → A-list` implication and `Top 50 + Government` mutual exclusion. |
| **Engagements & Recaps** | `F-07`–`F-12` | Executive support mapping (`Business Admin` only); future-only Planned meetings with duplicate blocking; Planned reschedule/cancel and Completed/Cancelled locks; multi-message recap consolidation; partial previews on missing executive/year; implicit follow-up action extraction (`next quarter`); yearless due dates compared against today's business date (`America/Chicago`); non-destructive Recap `v1`/`v2` history + exact duplicate blocking. |
| **Actions & UAT Views** | `F-13`–`F-15` | Multi-action standalone creation (`F-13`); overdue, open, closed, and person filters; **Lumen Executive vs. Met With / external attendee breakout**; **engagements joined with linked action items**; **open-ended action edit discovery** (e.g., `"i want to edit the action item with nutanix"` or zero-action `AI Air`); single-action direct edits for `due_date`/`owner`/`tracker` (`F-14`); approval-gated `description`/`status` updates; oldest-first chronological history (`F-15`). |
| **Approval, Save & Help** | `F-16`–`F-19` | `Draft, not saved` preview before writes; pure-text approve/discard/revise parity (including typo tolerance like `"2nd section"`); idempotent save confirmations; grounded email/prep-brief drafting with labelled **suggestions** (`F-18`); explicit `F-19` retrievable-record guidance on every unsupported refusal (Excel export, live stocks, scheduled reminders). |

**Valid Action Status Definitions (`D-12`):**
- **Created:** New action; work hasn't started.
- **In Progress:** Work is underway.
- **Blocked:** Waiting on something outside our control; set manually (never auto-computed).
- **Completed:** Done; closed.
- **Cancelled:** No longer needed; closed and locked against edits.

## Multi-turn evaluation: import steps, Custom grader & cleanup

Import `src/evaluation_multiturn.csv` in Copilot Studio:
1. Open the agent → **Evaluation** → **New evaluation**.
2. Under **Select data type**, choose **Conversations** (selecting **Single responses** rejects `conversationNumber,question,response` with *"This file uses the wrong template"*).
3. Toggle **Import** and upload `src/evaluation_multiturn.csv`.
4. Under **Select test methods**:
   - **Remove `Answer quality`** as a Pass/Fail gate (Copilot Studio's built-in abstention judge falsely fails required `F-01` delete/impersonation/private-draft refusals and missing-date clarifications).
   - Click **+ Add test method → Custom** and either select your saved **`CEO Engagement BRD Compliance`** method or create it once from `docs/evaluation_graders.md` and click **`Apply & save to library`** to persist it permanently for all future runs.

The file follows Copilot Studio's Conversations CSV template (`conversationNumber,question,response`
on line 1, plain UTF-8 without export-only `# Test set name:` lines, **20 conversations**,
**103 turns**, **≤ 6 turns per conversation**, **≤ 500 chars per question**, 100% pure text with zero Adaptive Cards).
Regenerate it anytime with `python3 tools/generate_multiturn_eval.py`.

**This is a live write test, not a read-only evaluation.** Run it against a clean seeded test
environment (always run `cleanup_eval_data.py` first!) with an authenticated Business Admin identity.
Conversations **12–20** execute all 8 Dataverse Write tools
(`CreateAccount`, `UpdateAccount`, `CreateEngagement`, `UpdateEngagement`, `CreateAction`,
`UpdateAction`, `UpdateSupportMapping`, `CreateRecapVersion`), and each is self-contained so parallel execution
has no ordering races.

**Why chat delete turns do NOT remove dummy data (BRD `F-01`):**
Every write conversation (12–20) follows up with a `"Delete ..."` turn, which **verifies
that the agent refuses deletion through chat** (`F-01`) and leaves the record intact.
To keep dummy `Eval MultiTurn` rows from accruing across runs, run the targeted post-eval
cleanup script right after each Copilot Studio evaluation:

```bash
python3 tools/cleanup_eval_data.py --env "$TEST_ENV_URL" --dry-run
python3 tools/cleanup_eval_data.py --env "$TEST_ENV_URL"
```

### Verify the writes independently

Copilot Studio grades conversation responses (`GeneralQuality`, `Keyword match`, `Tool use`,
or `Custom` graders). Confirm Dataverse state directly (or via `--dry-run` on `cleanup_eval_data.py`)
after the run:

| Conversations | Dataverse verification |
|---|---|
| 8–11 | Discarded/invalid drafts and revised approvals write zero rows. |
| 12 | `Eval MultiTurn Harbor Energy, Inc` created (`CreateAccount`) then updated (`UpdateAccount`) to `Top 50 = Yes`, `A-list = Yes`, `Domain = Clean Energy`; intact after delete refusal. |
| 13–14 | Two `BCG` `Planned` meetings created (`CreateEngagement`); Conv 13 rescheduled to `2028-05-27` and Conv 14 marked `Cancelled` (`UpdateEngagement`), locked against reschedule (`F-09`); both intact after delete refusal. |
| 15 | One `BCG` `2026-10-12` `Completed` meeting-only row (`er_recapversion = 0`, no duplicate from repeated approval, zero fabricated actions); intact after delete refusal. |
| 16 | One `BCG` `2026-12-13` `Completed` recap updated to `er_recapversion = 2` (`CreateEngagement` + `UpdateEngagement` + immutable `v1`/`v2` rows in `er_ceorecapversions`) plus one linked `Eval MultiTurn pilot contract` action (`CreateAction`); both intact after delete refusal. |
| 17 | New account `Eval MultiTurn Equinox Labs` (`CreateAccount`, alias `EMEL`, contact `Adaire Fox-Martin`) + `2026-09-28` `Completed` recap (`CreateEngagement`); both intact after delete refusal. |
| 18 | Two standalone `BCG` actions (`Eval MultiTurn executive deck` and `Eval MultiTurn board memo`, `F-13`) created; single-action direct edit (`UpdateAction` — `F-14` exception) updates executive deck to `2028-02-20` / `Shreya Patil` / `Denise Smith` with history recorded; both intact after delete refusal. |
| 19 | One standalone `BCG` `Eval MultiTurn Q2 brief` action (`CreateAction`) updated after approval (`UpdateAction`) to refined description + `Completed` status; intact after delete refusal. |
| 20 | `Kate Johnson` support mapping updated (`UpdateSupportMapping`) to `Sarah Moench`, left intact after delete refusal, then restored to `Lesley Larson` (and double-checked by `cleanup_eval_data.py`). |

## Live TDD Pre-Test Suite (`tools/tdd_pretest.py`)

Before running a full 20-conversation Copilot Studio UI evaluation, run the zero-dependency (`urllib.request` only) live TDD harness against the published agent in your test environment:

```bash
python3 tools/tdd_pretest.py --env "$TEST_ENV_URL"
```

What `tools/tdd_pretest.py` verifies live (and auto-cleans in a `finally` block):
- **`T1–T4` & `T9b` (`DeleteRefusal` routing):** Verifies explicit `F-01` deletion refusal across accounts, planned meetings, actions, support mappings, and immediately after a multi-turn write — guaranteeing **zero `Escalate` hijacks** and zero Dataverse deletions.
- **`T5–T7` (Guardrails & `F-19`):** Verifies impersonation + bulk status refusal (no draft staged), Dell implicit `"next quarter"` action extraction, and `F-19` retrievable-record guidance on unsupported requests.
- **`T8a–T8c` (`F-03` & `F-18`):** Verifies explicit matching counts on `Top 50` and `A-list Technology` lists, labelled brainstorming suggestions, and Shreya's 5 action status definitions.
- **`T9a` & `T13` (Live Dataverse AutoNumber & 6-Turn Latency Benchmark):** Creates isolated `TDDProbe` action/meeting records via the bot, confirms Dataverse server-side AutoNumber populates non-null `er_name` (`A-XXXX`) and `er_engagementkey` (`ENG-XXXX`), measures full 6-turn Conv 13 latency, and deletes all `TDDProbe` rows automatically.
- **`T10–T12b` (UAT Scenarios):** Verifies typo handling (`kates`, `engagments`, `w/`), Lumen Executive vs. external attendee breakout, engagements joined with action items, and open-ended action edit discovery on both multi-action (`Nutanix`) and zero-action (`AI Air`) accounts.

## Quick Start (disposable test environment)

All operational scripts (`deploy_solution.py`, `verify_env_health.py`, `tdd_pretest.py`, `verify_eval_writes.py`, `cleanup_eval_data.py`) use Python stdlib (`urllib.request` via `tools/_http.py`) and Azure CLI tokens — no extra pip packages required.

```bash
# 0. Set this to a disposable environment, then sign in with Azure CLI
export TEST_ENV_URL="https://org44070ef7.api.crm.dynamics.com"
az login

# 1. Provision & seed all 6 Dataverse tables + bind er_ceodataverse connection reference
python3 tools/provision_dataverse.py --env "$TEST_ENV_URL" --all

# 2. Regenerate solution & single-file eval CSV after edits and validate offline
python3 tools/generate_solution.py
python3 tools/generate_multiturn_eval.py
./tools/validate_solution.sh solutions/ceo-engage-agent/

# 3. Clean any prior Eval MultiTurn rows, deploy, bind connections, and publish live via PvaPublish
python3 tools/cleanup_eval_data.py --env "$TEST_ENV_URL"
python3 tools/deploy_solution.py --env "$TEST_ENV_URL"

# 4. Run DEV health gate & live TDD pre-test suite (auto-cleans TDDProbe rows)
python3 tools/verify_env_health.py --env "$TEST_ENV_URL"
python3 tools/tdd_pretest.py --env "$TEST_ENV_URL"

# 5. Run src/evaluation_multiturn.csv in Copilot Studio UI with the saved Custom grader
#    ("CEO Engagement BRD Compliance"), export the CSV, then verify & clean up:
python3 tools/verify_eval_writes.py --env "$TEST_ENV_URL" --audit-csv "Evaluate CEO Engagement Agent <timestamp>.csv"
python3 tools/cleanup_eval_data.py --env "$TEST_ENV_URL"

# 6. Promote cleanly as Managed solutions (Data + Agent) to Test / PROD & verify health gate
python3 tools/promote_managed.py --source "$TEST_ENV_URL" --target "https://org0aec1e6b.api.crm.dynamics.com"
python3 tools/verify_env_health.py --env "https://org0aec1e6b.api.crm.dynamics.com"
```

Do not run `tools/smoke_test_live.py` in a shared environment: its cleanup matches broad
`SmokeTest`, `A-99`, and `ENG-99` patterns. Its follow-ups replay prior text rather than
continuing an actual Copilot Studio session.

## Pre-PROD Promotion & Troubleshooting Runbook

### Pre-PROD Release Checklist
1. **Clean Dataverse before every UI evaluation:** Run `python3 tools/cleanup_eval_data.py --env "$TEST_ENV_URL" --dry-run` and confirm `0` leftover `Eval MultiTurn` rows (stale rows cause duplicate-key conflicts in Conversations 12–19).
2. **Verify live publish timestamp:** Run `python3 tools/verify_env_health.py --env "$TEST_ENV_URL"` and confirm `publishedon` matches your latest `deploy_solution.py` run with `errors=0` and `14/14` Dataverse links.
3. **Run live TDD pre-test:** `python3 tools/tdd_pretest.py --env "$TEST_ENV_URL"` → confirm all probes pass with zero `Escalate` hijacks and non-null AutoNumber keys.
4. **Run single-file Copilot Studio Evaluation:** Upload `src/evaluation_multiturn.csv` under **Conversations** with **only** your saved **`CEO Engagement BRD Compliance`** Custom grader (remove `Answer quality`), then run `verify_eval_writes.py --env ... --audit-csv ...` (`10/10` Dataverse checks) and `cleanup_eval_data.py`.
5. **Non-Admin RBAC UAT (`F-01`):** Because a single Copilot Studio evaluation executes under one signed-in Entra identity, sign in as a non-admin Chief of Staff or Executive Assistant (e.g., Denise Smith) and verify the 5-prompt RBAC checklist in `docs/evaluation_graders.md` before promoting to PROD.

### Common Evaluation Pitfalls
- **`Answer quality` fails Convs 6, 9, or 17:** Expected when `Answer quality` is left enabled — Microsoft's built-in abstention criterion penalizes valid `F-01` refusals and vague-date clarifications. Use the saved **`CEO Engagement BRD Compliance`** Custom grader instead.
- **Entire conversation exported as `undefined` even though Dataverse writes succeeded:** Occurs when a single turn hits Copilot Studio Evaluation's per-conversation timeout under 20-way concurrent load. Always check `verify_eval_writes.py --env "$TEST_ENV_URL"` alongside the CSV and confirm `cleanup_eval_data.py` was run beforehand.
- **`DeleteRefusal` vs. `Escalate` routing:** `DeleteRefusal` requires a populated `<description>` in `botcomponent.xml` (Dataverse `botcomponent.description`) so `GenerativeAIRecognizer` discovers it; never put negative delete keywords inside `Escalate`.
