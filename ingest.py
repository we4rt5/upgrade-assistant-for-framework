import argparse
import hashlib
import json
import os
from pathlib import Path

import requests

SOLR_URL = os.getenv("SOLR_URL", "http://127.0.0.1:8983/solr/framework").rstrip("/")
DOCUMENTS_PATH = Path(__file__).with_name("documents.json")
EMBEDDING_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
EMBEDDING_REVISION = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
INDEX_MARKER = "__framework_index__"


def load_documents():
    return json.loads(DOCUMENTS_PATH.read_text(encoding="utf-8"))


def ensure_vector_schema():
    schema = requests.get(f"{SOLR_URL}/schema", timeout=30)
    schema.raise_for_status()
    schema = schema.json()["schema"]
    field_type = {
        "name": "framework_vector", "class": "solr.DenseVectorField",
        "vectorDimension": 384, "similarityFunction": "cosine",
    }
    if not any(item["name"] == field_type["name"] for item in schema["fieldTypes"]):
        response = requests.post(f"{SOLR_URL}/schema", json={"add-field-type": field_type}, timeout=30)
        response.raise_for_status()
    if not any(item["name"] == "embedding" for item in schema["fields"]):
        response = requests.post(
            f"{SOLR_URL}/schema",
            json={"add-field": {"name": "embedding", "type": field_type["name"], "indexed": True, "stored": False}},
            timeout=30,
        )
        response.raise_for_status()


def solr_update(payload, timeout=60):
    response = requests.post(f"{SOLR_URL}/update", json=payload, timeout=timeout)
    response.raise_for_status()


def ingest(*, if_stale=False):
    documents = load_documents()
    ensure_vector_schema()
    fingerprint = hashlib.sha256(
        f"1:{EMBEDDING_MODEL}:{EMBEDDING_REVISION}".encode() + DOCUMENTS_PATH.read_bytes()
    ).hexdigest()
    if if_stale:
        response = requests.get(
            f"{SOLR_URL}/get", params={"id": INDEX_MARKER, "fl": "version_s"}, timeout=30,
        )
        response.raise_for_status()
        marker = response.json().get("doc") or {}
        response = requests.get(f"{SOLR_URL}/select", params={"q": "*:*", "rows": 0}, timeout=30)
        response.raise_for_status()
        if marker.get("version_s") == fingerprint and response.json()["response"]["numFound"] == len(documents) + 1:
            print(f"Solr index already contains {len(documents)} current documents.")
            return

    from sentence_transformers import SentenceTransformer

    encoder = SentenceTransformer(EMBEDDING_MODEL, revision=EMBEDDING_REVISION)

    texts = [
        f"Model: {doc['model']}\n"
        f"Section: {doc['section']}\n"
        f"Question: {doc['question']}\n"
        f"Answer: {doc['answer']}"
        for doc in documents
    ]
    embeddings = encoder.encode(texts, show_progress_bar=True)

    if if_stale:
        solr_update({"delete": {"query": "*:*"}})

    for start in range(0, len(documents), 64):
        batch = []

        for i in range(start, min(start + 64, len(documents))):
            doc = documents[i]
            batch.append({
                "id": str(i),
                "model_s": doc["model"],
                "question_t": doc["question"],
                "section_t": doc["section"],
                "answer_t": doc["answer"],
                "embedding": embeddings[i].tolist(),
            })

        solr_update(batch)

    if if_stale:
        solr_update([{"id": INDEX_MARKER, "version_s": fingerprint}])
    else:
        solr_update({"delete": {"id": INDEX_MARKER}})
    solr_update({"commit": {}})
    print(f"Indexed {len(documents)} documents with embeddings.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--if-stale", action="store_true", help="Refresh the dedicated Compose index when the corpus changes.")
    ingest(if_stale=parser.parse_args().if_stale)
