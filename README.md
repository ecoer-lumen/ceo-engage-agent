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
- **Copilot Studio Evaluation Format (`src/`):**
  - `src/evaluation_questions.csv` (`Question,Expected answer,type` — 62 cases covering `F-01`–`F-19`, UAT regressions, and `SLT Agent Testing (1).docx`)
  - `src/evaluation_questions.answer.csv` — upload to Copilot Studio **Evaluation** with **Answer quality + Meaning match**
  - `src/evaluation_questions.redirect.csv` — upload to Copilot Studio **Evaluation** with **Meaning match** (for refusals and preview/clarification turns)
  - `src/evaluation_questions.all.csv` — combined 2-column `Question,Expected answer` set

## Quick Start (Automated Deploy to `org44070ef7`)

```bash
# 0. Sign in with Azure CLI
az login

# 1. Provision & seed the 5 Dataverse tables + bind er_ceodataverse connection reference
python3 tools/provision_dataverse.py --env https://org44070ef7.api.crm.dynamics.com --all

# 2. Regenerate solution / eval files (after edits) and run offline validation + tests
python3 tools/generate_solution.py
python3 tools/generate_eval_csv.py && python3 tools/split_test_set.py
./tools/validate_solution.sh solutions/ceo-engage-agent/
pytest -q

# 3. Build ZIP, import solution into Dataverse, bind connection, and publish live via PvaPublish
python3 tools/deploy_solution.py --env https://org44070ef7.api.crm.dynamics.com

# 4. Run offline test suite (unit tests + solution validator + eval CSV check)
python3 tests/run_all.py

# 5. Deploy test-only eval runner flow & run live local-to-Dataverse smoke suite (reads + multi-turn writes + cleanup)
python3 tools/run_agent_eval.py --env https://org44070ef7.api.crm.dynamics.com --deploy-runner
python3 tools/smoke_test_live.py --env https://org44070ef7.api.crm.dynamics.com

# 6. (Optional) Run batch evaluation from src/evaluation_questions.csv
python3 tools/run_agent_eval.py --env https://org44070ef7.api.crm.dynamics.com --limit 15
```
