# Operations Guide

## Full guide context

Keep the full corpus in a local `documents.json`. To index it with Compose, set
`CORPUS_PATH=./documents.json` in `.env`. The repository ships a small
`documents.demo.json` sample. Compose mounts the chosen corpus read-only.
Full guide records use a `full_guide` field. Solr ranks the shorter search records.
For the final answer, the assistant adds the full text of up to two distinct
guides from those results. Evaluation traces record the guide IDs.

Refresh the full text in place with `uv run python hydrate_guides.py`. The
command keeps existing document IDs and uses the public Framework guide API.
See the [Framework Guides site information](https://guides.frame.work/Info/index)
when reviewing terms for redistribution of source material.

## Documentation change detection

Run the freshness check twice from the repository root.

```bash
uv run python check_guide_updates.py
```

The script fetches the [Bottom Cover Upgrade Kit guide](https://guides.frame.work/Guide/Upgrade+using+Bottom+Cover+Upgrade+Kit/774)
through the public guide API. It compares the title, summary, introduction,
ordered instructions, and conclusion, ignoring differences in whitespace.

- `INITIALIZED` — saved the first local snapshot.
- `UNCHANGED` — the guide text matches the saved snapshot.
- `CHANGED` — the guide text changed and the snapshot was updated.

The snapshot lives in `.guide-snapshots/`, which is ignored by Git. An HTTP or
snapshot error exits with a nonzero status. This prototype detects text changes
for one guide. Updating the RAG corpus and reindexing Solr are separate steps.

## RAG evaluation

The [final evaluation notebook](../04_Final_RAG_Evaluation.ipynb) includes saved
outputs. The [100 English test cases](../evaluation/framework-qa.json) include
90 documented answers, six clarification cases, and four questions outside
the corpus. Reference answers were written against the full corpus.

To reproduce the benchmark, use the project environment, a local copy of the
full corpus, a matching Solr index, and an Anthropic API key. The notebook
measures Hit@1, Hit@3, and MRR@3 for documented questions, then runs the RAG
assistant and grades answers in a separate Claude call. Completed cases are
saved in `.evaluation-runs/` so an interrupted run can be resumed.

## Run the monitoring stack

Install Docker Desktop or Docker Engine with Docker Compose. From a fresh copy
of this repository, copy the example and choose local passwords in `.env`.

```bash
cp .env.example .env
docker compose up --build -d
docker compose ps -a
```

If `.env` already exists, preserve it and fill in missing values from
`.env.example`. For an existing PostgreSQL volume, keep its original password.
If a local Streamlit process already owns a port, set `CHAT_PORT` or
`DASHBOARD_PORT` to an unused port in `.env`.

- [Chat](http://127.0.0.1:8501) takes questions and saves answers with their feedback.
- [Streamlit monitoring](http://127.0.0.1:8502) shows metrics and lets you inspect
  individual answers. Pick **Demo chat** to see messages sent in the default mode.
- [Grafana](http://127.0.0.1:3000/d/framework-monitoring) shows aggregate monitoring
  data. Sign in as `admin` with `GRAFANA_ADMIN_PASSWORD` from `.env`.

On first start, Compose prepares PostgreSQL and builds the Solr index from the
configured corpus. The example environment selects the demo corpus. The indexer downloads the pinned multilingual model from
Hugging Face on its first run. `db-schema` and `solr-index` should show **Exited (0)**.
PostgreSQL data, the Solr index, the model cache, and Grafana state persist in
named volumes. Grafana connects through a read-only role that can query monitoring
metrics without access to chat text. Service ports exposed to the host bind to
loopback. This is a local portfolio deployment.

### Monitoring demo without a Claude key

Send two messages in the chat and vote under each answer. In Streamlit monitoring,
choose **Demo chat** and inspect the saved responses. To populate the dashboards:

```bash
docker compose run --rm --no-deps dashboard python seed_monitoring.py --count 100
```

Choose **Synthetic data** in Streamlit or **synthetic** in Grafana. The generator
makes no model calls. Running it with the same seed and count does not duplicate
rows. Use a different `--seed` to add another batch.

### Live RAG and judge

In `.env`, set `CORPUS_PATH=./documents.json`, `APP_MODE=live`, `ENABLE_JUDGE=1`,
and `ANTHROPIC_API_KEY`. Set `CLAUDE_ANSWER_MODEL` to choose between
`claude-haiku-4-5` and `claude-haiku-5-5`. The online judge still uses Haiku 4.5.
Apply corpus and environment changes with:

```bash
docker compose up -d chat judge-worker
```

Ask a Framework question in the chat. The answer and exact grounding context
are saved together with a pending review. The separate worker grades the answer
against the evidence it received and records a verdict and explanation. Reload
the **Live chat** dataset in Streamlit to see the review. Judge spend appears
separately from answer spend. Results are model judgments that can be compared
with user feedback. Set `ENABLE_JUDGE=0` to stop creating new reviews.

### Closed beta

Set `BETA_MODE=1` and set `BETA_ACCESS_CODE` to a randomly generated invite
code, for example from `openssl rand -hex 24`. The chat keeps paid requests
within a shared rolling limit of five per minute and 40 per 24 hours by
default. Set `BETA_REQUESTS_PER_MINUTE` and `BETA_REQUESTS_PER_DAY` to tune it.
Set a separate spend limit for the API workspace in Claude Console.

The default beta records request metrics and votes. The app keeps the chat
history in session memory, sends search queries to Solr and sends the live
conversation context to Claude. Set `BETA_STORE_CHAT_TEXT=1` only when collecting transcripts for
a defined test and retention period. The online judge requires stored chat
text, and beta users see a notice when transcript storage is enabled.

Compose binds host ports to loopback. For a remote pilot, route just the chat
through HTTPS and keep the dashboards and database on the private side.

To run the beta model comparison locally against the full corpus and Solr:

```bash
uv run python compare_answer_models.py
```

The comparison checks the clarification before the model runs, then tests
both answer models on the same questions with a reference-based grader.
Checkpoints stay in `.evaluation-runs/`.

### How the monitoring code fits together

1. `rag_helper.py` captures the text sent to Claude when it generated the
   answer. For a tool call, this includes the returned search text. For the
   final call with expanded guides, it includes those guides.
2. `app.py` passes the captured text to `save_request()`. In one PostgreSQL
   transaction, `db.py` saves the question, answer, model calls, and pending
   review. They share the same `request_id`. The user can rate the answer as
   soon as this transaction succeeds.
3. `judge_worker.py` claims one pending review at a time and calls `judge.py`,
   which asks Claude for a structured verdict and a short explanation. A
   failed review appears on the dashboard while the original answer stays
   available. Reviews marked failed stay available for inspection.
4. `db_query.py` reads the combined monitoring data. Streamlit can show the
   original text and explanation. Grafana reads metrics from the shared SQL
   view. Both dashboards can switch between live, demo, and synthetic rows.

Useful checks:

```bash
docker compose logs db-schema solr-index
docker compose logs --tail=50 chat judge-worker
docker compose stop
```
