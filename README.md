# Project Sankalp claims workbench

Read-only demonstration application for exact claim lookup and descriptive claims-register reporting, plus an optional LangGraph RAG guide over a clearly labeled synthetic corpus. The LLM is isolated to the guide: it does not receive claim rows or source extracts and cannot make claim, policy, or financial decisions. All records shipped in this public repository are synthetic examples.

## Project layout

```text
app.py                 FastAPI endpoints and response bounds
agent/data_access.py   Typed read-only CSV loading and source-row lineage
agent/rules.py         Non-adjudicative diagnostics and report calculations
agent/workflows.py     LangGraph claim, report, and guide branches
agent/rag.py           Synthetic-corpus retrieval and optional guide LLM
public/                Responsive workbench
tests/                 API, loader, rules, workflow tests
data/demo/             Small synthetic records for local run and tests
data/synthetic/        Synthetic-only RAG guide; not client data or policy
```

The app defaults to the synthetic records in `data/demo`. Set `SANKALP_DATA_DIR` to use a different approved local extract directory; a relative value is resolved from this project directory. Never commit source extracts, customer information, recordings, or case documents. The `.gitignore` excludes local example and packaged CSVs.

Create or refresh the package from this directory:

```powershell
python package_data.py
```

The packager validates and copies only `expiry_claims.csv`, `batch_master.csv`, `stockist_master.csv`, and `sku_master.csv` into `data/packaged`, then writes `manifest.json` with row counts, file sizes, and SHA-256 hashes. Its default source is the synthetic demo data. Do not package, commit, or deploy non-synthetic records without explicit authorization and an approved access-controlled host. The synthetic RAG corpus is stored at `data/synthetic/rag_documents.json`; every entry is labeled synthetic.

## Run locally

From this directory, install the declared dependencies and start with:

```powershell
python -m pip install -r requirements.txt
python -m pip install uvicorn pytest httpx
python -m pytest -q
python run.py
```

Open `http://127.0.0.1:8000`.

On the first launch, `run.py` creates `.env` from `.env.example` if needed. If neither `OPENROUTER_API_KEY` nor `OPENAI_API_KEY` is configured in `.env` (or the process environment), it offers a hidden key-entry prompt for the optional synthetic guide. Press Enter to skip; claim review and reports still work without a key. If a key is already configured, setup is skipped. Do not commit `.env` or share its contents.

## Optional synthetic RAG guide

The claim-review and claims-report routes are deterministic and work without a model key. The separate `POST /api/guide/ask` route retrieves up to three relevant entries from `data/synthetic/rag_documents.json` and uses LangGraph plus an OpenAI-compatible chat model to answer only from those retrieved entries. The corpus is synthetic application guidance, not client policy, a real claim record, or legal advice.

You can also configure **one** provider key manually in `.env`:

```text
OPENROUTER_API_KEY=your-rotated-openrouter-key
OPENROUTER_MODEL=openai/gpt-4o-mini
```

Or set `OPENAI_API_KEY` and `OPENAI_MODEL`. OpenRouter keys use the OpenRouter endpoint; OpenAI keys use the OpenAI endpoint. `.env` is ignored by Git. Never paste secrets into source files, slides, logs, or chat. A guide question and the retrieved synthetic passages are sent to the configured provider; claim rows, source CSVs, and report data are not retrieved or sent by this route. Do not enter identifiers, names, records, or confidential text. Provider usage cost is not yet measured. If no key is configured, the guide returns HTTP 503; if retrieval finds no relevant synthetic material, it makes no provider call.

## API routes

- `GET /api/health`
- `POST /api/claims/review` with `{"claim_no":"DEMO-CLM-001"}`
- `POST /api/reports/claims` with `{"period_start":"2024-04-01","period_end":"2024-04-30","stockist_code":"STK-DEMO-01"}`; stockist code is optional.
- `POST /api/guide/ask` with `{"question":"What does a needs-review result mean?"}`; synthetic guide only, optional model key.

Claims are matched exactly. Repeated identifiers and history matches remain review candidates. Reports use the supplied `claim_date` as a descriptive grouping field and do not silently deduplicate rows or replace missing amounts with zero. These outputs are not policy or financial decisions.

The health endpoint verifies that all four required CSV extracts load and returns row counts; it returns HTTP 503 when data is missing or invalid. The claim and report routes require no model key. The optional synthetic guide requires one provider key.

## Validation

Run the unit and API tests from this directory:

```powershell
python -m pytest -q
```

The synthetic demo data is for software demonstration and test coverage only. Results from it are not business findings or acceptance evidence. The project requires business UAT, policy review, and deployment authorization before any non-synthetic use.
