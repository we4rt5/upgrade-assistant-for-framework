# Upgrade Assistant for Framework Laptops

A chatbot that helps owners of Framework Laptop 12, 13, 13 Pro, and 16 check which parts are compatible.

![The assistant asks for the processor before recommending a memory form factor](docs/images/chat-clarification.png)

## How it works

1. **Configuration check.** The app checks whether it has enough information for recommendations that depend on the laptop model or processor.
2. **Document retrieval.** Solr combines keyword and vector search. The assistant can include the full guide when a question concerns a specific procedure.
3. **Answer and monitoring.** Claude answers with sources, and Streamlit collects user feedback. PostgreSQL stores the metrics that Streamlit and Grafana display. When enabled, a separate worker grades answers against the retrieved documentation.

## Evaluation

The benchmark covers 100 questions. It includes 90 documented questions, six that require clarification, and four outside the knowledge base. A separate Claude call grades each response against its reference answer.

| Metric | Result |
| --- | ---: |
| Answers that passed reference-based grading | **94 / 100** |
| Questions where the assistant correctly asked for clarification | **6 / 6** |
| Reference document in the top three Solr results | **82.2%** |
| Documented answers citing a reference source | **86.7%** |

Claude Haiku 4.5 is the closed beta default. On the same benchmark, Haiku 5.5 passed 88 of 100 questions. Estimated run costs, including grading, were **$0.77** for Haiku 4.5 and **$0.19** for Haiku 5.5. [Executed evaluation notebook](04_Final_RAG_Evaluation.ipynb)

## Monitoring

![Streamlit dashboard showing answer latency, votes, and estimated costs](docs/images/monitoring.png)

*The dashboard uses synthetic data in this screenshot. Benchmark results are reported in the evaluation section.*

## Run locally

Install Docker with Compose. From a fresh clone, copy the example environment file and set your local passwords.

```bash
cp .env.example .env
```

Start the stack:

```bash
docker compose up --build -d
```

- [Chat](http://127.0.0.1:8501)
- [Streamlit dashboard](http://127.0.0.1:8502)
- [Grafana dashboard](http://127.0.0.1:3000/d/framework-monitoring)

Demo mode lets you try the chat interface, voting, and monitoring without a Claude API key. Live mode answers questions from a local documentation corpus using an Anthropic API key. [Setup, synthetic data, and model comparison](docs/operations.md)
