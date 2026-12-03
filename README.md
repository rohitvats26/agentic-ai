# NAGP Agentic AI Assignment: Band 2 and 3.1

Two deliverables, one project:

| Task | What it is | Where |
|---|---|---|
| **Task 1** | **Sunrise Hostel Concierge**: a single AI agent (LangChain `create_agent`) with tools served over **MCP**, **human approval** enforced in code, **context injection**, short-term **memory**, a **step limit**, and a Streamlit chat UI. The model is chosen by config (OpenAI/ChatGPT, Gemini, Groq or Claude). | [`task1_hostel_concierge/`](task1_hostel_concierge/README.md) |
| **Task 2** | **Smart Incident Response Agent** for ShopNow: an **n8n** workflow with redaction, context enrichment, an AI Agent using a Google Sheets team directory as a tool, validation and a plain-language answer. | [`task2_n8n_incident_response/`](task2_n8n_incident_response/README.md) |

## Project layout

```
nagp-agentic-ai-assignment/
├── README.md                          this file
├── data/                              ALL sample data, in one place
│   ├── guests.json                    Task 1 mock data (6 guests, pristine; the app never edits it)
│   ├── team_directory.csv             Task 2 Team Directory sample data (for the Google Sheet)
│   └── bookings.runtime.json          Task 1 working copy, created at run time (git-ignored)
├── task1_hostel_concierge/            Task 1 code
│   ├── app.py                         Streamlit UI
│   ├── concierge/                     agent, MCP client, middleware (approval, step limit), providers, UI components
│   ├── hostel_mcp/                    MCP server (the two tools) and its data repository
│   ├── hostel_core/                   shared rules (booking state machine), identity, data paths
│   ├── scripts/run_reference_prompts.py   prints the R1 to R4 trace
│   ├── tests/  .env.example  pyproject.toml  uv.lock
├── task2_n8n_incident_response/       Task 2 code
│   ├── workflow/shopnow_incident_response.json   the n8n export to import
│   ├── code/                          the four Code nodes (JavaScript)
│   ├── build_workflow.py              builds the workflow JSON from code/
│   └── tests/
└── docs/                              deliverable documents only
    ├── design-note.md                 Task 1: why an agent, where the loop runs, how approval is enforced
    ├── reference-prompt-traces.md     Task 1: R1 to R4 and step-limit traces (+ UI screenshots)
    ├── screenshots/                   Task 1: R1 to R4 and step-limit screenshots (stand-in model)
    ├── google-sheet-setup.md          Task 2: sheet + credentials setup
    ├── thresholds.md                  Task 2: severity and urgency thresholds
    ├── sample-scenarios.md            Task 2: the four scenarios, input and output
```

## Run Task 1
```bash
cd task1_hostel_concierge
uv sync
cp .env.example .env        # set LLM_PROVIDER, its API key, and HOSTEL_MCP_SECRET
uv run python -m hostel_mcp          # terminal 1: MCP server
uv run streamlit run app.py          # terminal 2: chat UI
uv run pytest                        # tests (no API key needed)
```

## Run Task 2
1. Create the Google Sheet from `data/team_directory.csv` ([setup](docs/google-sheet-setup.md)).
2. Import `task2_n8n_incident_response/workflow/shopnow_incident_response.json` into n8n and link your **Groq** and Google Sheets credentials.
3. Edit the **Incident Input** node and click **Execute workflow**.
4. Optional checks: `cd task2_n8n_incident_response && node --test tests/*.test.js`
