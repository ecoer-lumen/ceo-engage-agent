# CEO Engagement Agent — Microsoft Copilot Studio Edition

Equivalent implementation of the **SLT / CEO Engagement Agent** (`SLT_Engagement_Agent_Business_Requirements.pdf`, features `F-01`–`F-19`) built natively on **Microsoft Copilot Studio + Microsoft Dataverse**, combining the deployment/evaluation automation from `../dso-bot` with the typed Dataverse provisioning pattern from `../lighthouse-bot-init`.

## Highlights

- **Full Read + Write Dataverse Integration (`er_ceodataverse`):**
  - **5 Dataverse Tables** (`er_ceouser`, `er_ceosupportmapping`, `er_ceoaccount`, `er_ceoengagement`, `er_ceoaction`) eliminating projection bugs (`Account: not set`, raw `Engagement: <id>`, missing changed-field history, and `No` vs. `Not classified` conflation).
  - **5 Read Connector Tools:** `ListUsers`, `ListSupportMappings`, `ListAccounts`, `ListEngagements`, `ListActions`
  - **7 Write Connector Tools (Approval-Gated):** `CreateAccount`, `UpdateAccount`, `CreateEngagement`, `UpdateEngagement`, `CreateAction`, `UpdateAction`, `UpdateSupportMapping`
  - **Zero Delete Tools + Deterministic `DeleteRefusal` Topic:** Enforces `F-01` (accounts, engagements, and actions can never be deleted through chat for any role).
- **Business Rules & Guardrails (`F-01`–`F-19`):**
  - Authenticated identity & role scoping (`Business Admin`, `Chief of Staff`, `Executive Assistant`, `Executive`); ignores roles/emails claimed in chat (`AC-02`) and prompt injection inside pasted notes (`AI-07`).
  - Preview-before-write & pure-text card parity (`yes`, `approve`, `save`, `save recap`, `save meeting`, `save actions`, `save change`, `discard`, `show more`), with narrow single-action direct edits for `due_date`, `owner`, and `tracker` (`F-14`).
- **Copilot Studio Evaluation Format (`src/` & `docs/evaluation_graders.md`):**
  - **`src/evaluation_multiturn.csv`** — 20-conversation multi-turn Copilot Studio upload set (≤ 6 turns/conv, live reads + all 7 Dataverse write tools + `F-01` delete refusal). Use the **Custom** grader in `docs/evaluation_graders.md` instead of `Answer quality` alone so valid refusals pass.
  - **`src/evaluation_multiturn_nonadmin.csv`** — 5-conversation non-admin (`CoS`/`EA`) scoped RBAC set (run signed in as a non-admin test user).
  - **`src/evaluation_tool_use.csv`** — 10-case Single-response companion set for Copilot Studio's **Tool use** grader.
  - **`tools/verify_eval_writes.py`** + **`tools/cleanup_eval_data.py`** — deterministic Dataverse write + transcript verifier and surgical post-run cleanup.
  - `src/evaluation_questions.csv` and its `.answer.csv`, `.redirect.csv`, and `.all.csv` splits are the legacy single-turn set.

## Multi-turn evaluation: import steps & cleanup

Import `src/evaluation_multiturn.csv` in Copilot Studio:
1. Open the agent → **Evaluation** → **New evaluation**.
2. Under **Select data type**, choose **Conversations** (selecting **Single responses** rejects `conversationNumber,question,response` with *"This file uses the wrong template"*).
3. Toggle **Import** and upload `src/evaluation_multiturn.csv`.

The file follows Copilot Studio's Conversations CSV template (`conversationNumber,question,response`
on line 1, plain UTF-8 without export-only `# Test set name:` lines, **20 conversations**,
**≤ 6 turns per conversation**, **≤ 500 chars per question**, 100% pure text with zero Adaptive Cards).
Regenerate it anytime with `python3 tools/generate_multiturn_eval.py`.

**This is a live write test, not a read-only evaluation.** Run it against a seeded test
environment with an authenticated Business Admin identity (required for account creation
and support mapping). Conversations **12–20** execute all 7 Dataverse Write tools
(`CreateAccount`, `UpdateAccount`, `CreateEngagement`, `UpdateEngagement`, `CreateAction`,
`UpdateAction`, `UpdateSupportMapping`), and each is self-contained so parallel execution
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
| 13–14 | Two `BCG` `Planned` meetings created (`CreateEngagement`); Conv 13 rescheduled to `2028-05-27` and Conv 14 marked `Cancelled` (`UpdateEngagement`); both intact after delete refusal. |
| 15 | One `BCG` `2026-10-12` `Completed` meeting-only row (`er_recapversion = 0`, no duplicate from repeated approval, zero fabricated actions); intact after delete refusal. |
| 16 | One `BCG` `2026-12-13` `Completed` recap updated to `er_recapversion = 2` (`CreateEngagement` + `UpdateEngagement`) plus one linked `Eval MultiTurn pilot contract` action (`CreateAction`); both intact after delete refusal. |
| 17 | New account `Eval MultiTurn Equinox Labs` (`CreateAccount`) + `2026-09-28` `Completed` recap (`CreateEngagement`); both intact after delete refusal. |
| 18 | One standalone `BCG` `Eval MultiTurn executive deck` action (`CreateAction`) directly updated (`UpdateAction` — `F-14` exception) to `2028-02-20` / `Shreya Patil` with history recorded; intact after delete refusal. |
| 19 | One standalone `BCG` `Eval MultiTurn Q2 brief` action (`CreateAction`) marked `Completed` after approval (`UpdateAction`); intact after delete refusal. |
| 20 | `Kate Johnson` support mapping updated (`UpdateSupportMapping`) to `Sarah Moench`, left intact after delete refusal, then restored to `Lesley Larson` (and double-checked by `cleanup_eval_data.py`). |

## Quick Start (disposable test environment)

```bash
# 0. Set this to a disposable environment, then sign in with Azure CLI
export TEST_ENV_URL="https://YOUR-TEST-ENV.api.crm.dynamics.com"
az login

# 1. Provision & seed the 5 Dataverse tables + bind er_ceodataverse connection reference
python3 tools/provision_dataverse.py --env "$TEST_ENV_URL" --all

# 2. Regenerate solution / eval files (after edits) and run offline validation + tests
python3 tools/generate_solution.py
python3 tools/generate_eval_csv.py && python3 tools/split_test_set.py
./tools/validate_solution.sh solutions/ceo-engage-agent/
pytest -q

# 3. Build ZIP, import solution into Dataverse, bind connection, and publish live via PvaPublish
python3 tools/deploy_solution.py --env "$TEST_ENV_URL"

# 4. Run offline test suite (unit tests + solution validator + eval CSV check)
python3 tests/run_all.py

# 5. Verify DEV health gate & generate multi-turn Copilot Studio evaluation CSVs
python3 tools/verify_env_health.py --env "$TEST_ENV_URL"
python3 tools/generate_multiturn_eval.py

# 6. Promote cleanly as Managed solutions (Data + Agent) to Test / PROD & verify health gate
python3 tools/promote_managed.py --source "$TEST_ENV_URL" --target "https://org0aec1e6b.api.crm.dynamics.com"
python3 tools/verify_env_health.py --env "https://org0aec1e6b.api.crm.dynamics.com"

# 7. After running src/evaluation_multiturn.csv, verify writes deterministically & clean up dummy rows
python3 tools/verify_eval_writes.py --env "$TEST_ENV_URL" --audit-csv "Evaluate CEO Engagement Agent <timestamp>.csv"
python3 tools/cleanup_eval_data.py --env "$TEST_ENV_URL"
```

Do not run `tools/smoke_test_live.py` in a shared environment: its cleanup matches broad
`SmokeTest`, `A-99`, and `ENG-99` patterns. Its follow-ups replay prior text rather than
continuing an actual Copilot Studio session.
