# CKMapper

A transparent AI schema-mapping agent: **Human in the Loop by Design**
(research prototype for CAS 764, McMaster University).

CKMapper maps the columns of one or more **source** databases to a **global** schema (for example the OMOP Common Data
Model). Everything is stored in MongoDB: CKMapper's own records, the schema catalog, the source and global data, and the
loads. For every global column it profiles the sources, scores candidates with three
matchers (name, meaning, values), asks an LLM to rerank the shortlist, and then decides, per a deferral policy, whether to
**accept**, **reject** or **ask you**. Every action streams live to a dashboard, every step can be reverted (with its
dependants), and accepted mappings compile to all-or-nothing MongoDB loads that can be undone exactly.

---

## 1. Run it

1. **Double-click `start-ckmapper.bat`.**
2. First run only: it creates `backend\.env` from `backend\.env.example` and opens it. Set
   - `MONGODB_URL` and `MONGODB_DB` (your MongoDB Atlas connection string and database name) and
   - `OPENROUTER_API_KEY` (or `ANTHROPIC_API_KEY` / `OPENAI_API_KEY`),

   save, and double-click `start-ckmapper.bat` again.
3. The script installs what is missing (Python packages once, `npm install` once), checks that MongoDB answers,
   starts the backend (<http://localhost:8000>) and frontend (<http://localhost:5173>) in two windows, and opens the app
   in your browser. The first start downloads about 1-2 GB of Python packages (PyTorch and friends).
4. Sign in with the development credentials from `backend\.env` (default `admin@admin.ca` / `password`).
5. **To stop:** close the two server windows, or double-click `stop-ckmapper.bat`.

**Requirements:** Windows, Python 3.11+, Node.js 18+ (with npm). If one is missing, the script says which and waits.

The script uses paths relative to its own folder, so the project can live anywhere, including folders with spaces.
Set the environment variable `CKMAPPER_NO_BROWSER=1` to stop it from opening the browser or Notepad (useful for automation).

## 2. Configuration (`backend\.env`)

| Variable | Meaning |
|---|---|
| `MONGODB_URL`, `MONGODB_DB` | MongoDB for everything CKMapper stores, e.g. `mongodb+srv://user:password@cluster0.xxxxx.mongodb.net/` and `ckmapper_db`. URL-encode special characters in the password (`@` `%40`) and allow your IP under Atlas **Network Access**. |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | The one seeded user (development credential: change before any deployment). Only the bcrypt hash is stored. |
| `JWT_SECRET` | Long random string used to sign tokens. The backend warns at startup if it is still the example value. |
| `ACCESS_TOKEN_MINUTES`, `REFRESH_TOKEN_DAYS` | Token lifetimes (30 minutes / 7 days). |
| `LLM_PROVIDER`, `LLM_MODEL` | Defaults for the Settings page (`openrouter`, `anthropic`, `openai` or `stub`); default `nvidia/nemotron-3-ultra-550b-a55b:free` through OpenRouter. |
| `OPENROUTER_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` | API keys. They live only here and are never sent to the browser. |
| `FRONTEND_ORIGIN` | Allowed CORS origin (default `http://localhost:5173`); an `https://` origin turns on the Secure cookie flag. |
| `AGENT_STEP_DELAY` | Seconds between agent steps (default 0.4) so the live feed is readable. |
| `DATABASE_URL` | Optional, only for `scripts\migrate_to_mongo.py`: the old PostgreSQL (Supabase) database to copy from. |

Thresholds, top-k, question budget, samples per column, temperature, matcher weights, provider and model are edited on the
**Settings** page. Token prices (for the cost estimate) are entered there too; with price 0 the cost shows $0.

## 3. A first walkthrough (demo data, no downloads)

1. **Schemas > Global schema > Load demo data.** Creates `global_schema.person(person_id, birth_date, gender)` and the
   source `clinic_b.patients(pt_no, bd, gndr, adm_dt)` with 50 synthetic rows, plus a demo answer key.
2. **Mapping projects > New project:** tick table `person` and source `clinic_b`.
3. **Live run > Start.** Watch the feed. With the default thresholds all three columns need your decision, so the
   **decision dialog** opens: the global column beside the candidates, per-matcher scores, the LLM's rationale, sample
   values. Use Accept / Reject / Edit / Show samples, or type a command such as `use bd; it means birth date`.
4. **Mappings:** see the accepted correspondences, the generated load (a MongoDB pipeline), and press **Execute load**. Documents are tagged with
   `load_step_id`.
5. **Revert** a step on the Live run page: pick "this step and its dependants" or "full rollback after this step", check the
   preview ("These steps will roll back: 3, 4. These stay: 1, 2"), then say *why* and *what to do instead*. The answer
   becomes a **learned rule** (Provenance > Learned rules) and only the rolled-back steps are re-run. Reverting a mapping
   also rolls back its load and deletes exactly those rows.
6. **Evaluation:** upload an answer key CSV, compute precision / recall / F1 and the rest, run E2-E4, enter survey results,
   export CSV.

## 4. How it works

**Matchers** (all local, no data leaves the machine):
- *Name*: fuzzy text (rapidfuzz) plus abbreviation detection (`bd` = initials of `birth_date`, `gndr` = `gender`).
- *Meaning*: cosine similarity of `all-MiniLM-L6-v2` sentence embeddings of name, type, description and example values.
- *Values*: type compatibility, key-likeness, and (when the target holds data) format, range and Jaccard overlap.

**Deferral policy** for the top candidate *c* with combined score *s* (weighted mean of the matchers):
- ASK if the matchers disagree on the top candidate (disagreement rule on);
- ACCEPT if `s >= tau_high` and the matchers agree; REJECT if `s < tau_low`; otherwise ASK.
- Questions are ordered by impact (key columns first, then the least certain) and capped by a per-source budget. Questions
  beyond the budget are decided automatically and labelled as such.

**LLM:** only table/column names, descriptions, data types, matcher scores and at most *N* sample values per column are
sent; never whole tables. Replies must be strict JSON (validated, one retry); on failure the agent falls back to score order.
Every call is logged with tokens and cost (Overview and Evaluation show the total).

**Steps and provenance:** every action is a step with `depends_on`; every decision and revert is logged with evidence,
actor and reason (Provenance page: decision log, step graph, revert history, learned rules).

**Loads:** each load step is all-or-nothing. It converts every mapped value to the global column's type and counts the
values that cannot be converted or are NULL in a NOT NULL column; if any exist, nothing is written and the failure is
recorded. It also refuses what the old database constraints refused (NOT NULL global columns left unmapped, duplicate
primary keys). Otherwise the documents are inserted, each tagged with the load step's id; if an insert fails halfway, the
documents already written are deleted again. The Mappings page shows each load as a MongoDB aggregation pipeline
(`$project` with `$convert`, then `$merge`).

**Experiments (E2 budget sweep, E3 ablation, E4 error injection)** replay the deferral policy on cached matcher scores with
an *oracle user* that answers from the answer key. The LLM rerank is left out so runs are repeatable and free. E4 plants
wrong matches (some type-compatible, some not) and reports how many are caught by a question, accepted silently, and then
fail on load.

## 5. Project layout

```
CKMapper/
  start-ckmapper.bat   stop-ckmapper.bat   README.md   .gitignore
  frontend/            React (Vite) app: src/pages, src/components, src/state, src/api, src/__tests__
  backend/             FastAPI app
    app/api            REST routers + WebSocket         app/agent        orchestrator, events, answers
    app/matchers       name, meaning, values            app/combiner.py  app/deferral.py
    app/llm            provider adapters, rerank        app/matching.py  matching pipeline
    app/revert         cascade + full rollback          app/rules        learned rules
    app/loadgen.py     load compiler + type conversion  app/loader       all-or-nothing loads
    app/evaluation     metrics, surveys, CSV export     app/experiments  E2/E3/E4/E7 simulator
    app/schemas        catalog, DDL/SQL reader, import  app/profiler     column profiling
    app/store.py       MongoDB unit of work + indexes   app/models       document classes (one per collection)
    app/cascade.py     project / source deletes         scripts/         benchmarks, migrate_to_mongo.py
    tests/             pytest (in-memory MongoDB)
```
**Everything is in MongoDB (`MONGODB_DB`).**
- *The schemas being mapped* are described in the catalog collection `catalog_tables`: one document per table with its
  columns, types (PostgreSQL-style names such as `integer`, `character varying(50)`, as in the OMOP DDL), nullability,
  primary/foreign keys and descriptions. The global schema is the namespace `global_schema`, each source is `src_<name>`.
- *The data*: each table's rows are documents in the collection `<namespace>.<table>`, e.g. `src_clinic_b.patients` and
  `global_schema.person`. Dates and timestamps are BSON dates, numbers are numbers; an empty value is simply absent.
  Loaded global documents carry `load_step_id`.
- *CKMapper's own records*, one collection per kind: `users`, `settings`, `sources`, `profiles`, `answer_keys`,
  `projects`, `match_results`, `candidates`, `llm_calls`, `llm_cache`, `runs`, `steps`, `questions`, `decisions`,
  `events`, `revert_events`, `rules`, `mapping_rules`, `loads`, `eval_runs`, `survey_responses`, plus `counters` for
  integer ids. Indexes are created at startup.

DDL and `.sql` files are read, never executed: CREATE TABLE, PRIMARY/FOREIGN KEY, COMMENT ON and INSERT ... VALUES
statements are parsed into the catalog and the collections; anything else in the file is ignored.

**Copying the old PostgreSQL (Supabase) database:** set `DATABASE_URL` in `backend\.env` and run
`.venv\Scripts\python scripts\migrate_to_mongo.py` (add `--replace` to overwrite data already in MongoDB). It copies the
app records (ids kept) and every `global_schema` / `src_*` table with its definition and rows; PostgreSQL is only read.

## 6. Tests

```bash
cd backend
.venv\Scripts\python -m pytest          # 108 tests, all on an in-memory MongoDB (mongomock): no network needed
cd ..\frontend
npm test                                # 11 tests, React Testing Library
npm run build                           # production build check
```

### Reproducing the experiments

Added for the benchmark study (MIMIC to OMOP with names and descriptions only; Synthea to OMOP with values):

- Import a column description file or a schema-only source (Schemas page, CSV import; `POST /schemas/{id}/descriptions`, `POST /sources/{id}/schema`).
- LLM responses are cached in the database (Settings, "LLM cache"), and columns are scored by 4 parallel workers (`AGENT_WORKERS`).
- Evaluation reports target-level and pair-level metrics; the E7 tab sweeps tau_high; E3/E4 accept "unlimited" budgets.
- `backend\scripts\prepare_benchmarks.py` downloads the public files; `backend\scripts\run_benchmarks.py` has the steps
  `setup`, `projects`, `offline`, `estimate`, `runs` and `e5`. The runs make real LLM calls (about 700 Claude calls in the
  reported study, which was run on the earlier PostgreSQL version of the storage).

Backend coverage includes the deferral policy, revert cascade (dependent vs full), the MongoDB store and cascades, the
DDL/SQL reader and importers, load generation and type conversion, all-or-nothing loads and revert deleting exactly one
`load_step_id`, evaluation metrics, learned rules, LLM JSON handling and authentication.

## 7. Manual commands

```bash
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m app.check_db          # can the backend reach MongoDB?
.venv\Scripts\python -m uvicorn app.main:app --port 8000

cd frontend
npm install
npm run dev
```

## 8. Troubleshooting

| Symptom | Fix |
|---|---|
| "Python 3.11 or newer was not found" | Install Python from python.org and tick *Add python.exe to PATH*. |
| "MongoDB is not reachable" | Check `MONGODB_URL` (password URL-encoded) and that your IP is allowed under Atlas **Network Access**. |
| Pages say "The database is busy or unreachable" | MongoDB did not answer in time: check your connection and Atlas **Network Access**, then retry. |
| Login says "Cannot reach the backend" | The *CKMapper Backend* window crashed or is closed; read its last lines. |
| "Too many failed attempts" | Login is throttled after 5 failures in 5 minutes; wait, or restart the backend. |
| LLM calls fail | Use **Settings > Test LLM connection**; check the key in `backend\.env` and the model name. The agent keeps working with score order. |
| Port 8000 or 5173 busy | Run `stop-ckmapper.bat`, or close whatever uses the port. |

## 9. Security notes

- API keys live only in `backend\.env` (git-ignored) and are never sent to the browser.
- The access token is kept in memory; the refresh token is an httpOnly, SameSite cookie, so no token sits in JS-readable
  storage. The WebSocket takes the short-lived access token in its URL (browsers cannot set headers on a WebSocket).
- Login is rate-limited; every route except login, refresh and health requires a valid access token.
- The seeded admin is a development credential. Change it, and set a real `JWT_SECRET`, before any deployment.
- Uploaded `.sql` and DDL files are parsed, never executed, so they cannot run commands against the database. This is
  still a single-admin development tool; do not expose it to untrusted users.

## 10. Free datasets

The **Datasets** page links to MIMIC-III demo (PhysioNet), Synthea, the Genomic Data Commons open-access data and the OHDSI
CDM DDL, and explains how to import them. CKMapper never downloads anything by itself. Answer keys come from the ReMatch,
SMAT/OMAP and Magneto benchmark repositories (the page gives GitHub searches; check each repository and its licence).

## 11. Known limitations

- One mapping rule covers one global table fed from one source table; a global table fed from several source tables gets one rule each.
- A load fails as a whole if any value cannot be converted (by design: no silent partial loads).
- Matching and loading run on a single backend process; a server restart stops a running run (it can be resumed).
- Matchers are heuristic: the default `tau_high` is 0.70; raise it and more columns are asked rather than auto-accepted. Tune thresholds on the Settings page, and try them first on the Evaluation page.
