import json
import re
from collections import defaultdict

from datetime import UTC, datetime
from time import perf_counter
from metrics import LLMCallRecord

import requests
from anthropic import Anthropic
from dotenv import load_dotenv
from sentence_transformers import SentenceTransformer

from compatibility import configuration_question, detect_laptop_models, question_with_clarification
from hydrate_guides import framework_guide_id
from ingest import EMBEDDING_MODEL, EMBEDDING_REVISION, SOLR_URL, load_documents
from model_config import ANSWER_MODELS, CANDIDATE_MODEL, answer_model, estimate_cost


load_dotenv()
client = Anthropic()
documents = load_documents()
document_ids = {id(doc): index for index, doc in enumerate(documents)}
full_guides_by_id = {
    doc["full_guide"]["guide_id"]: doc for doc in documents if "full_guide" in doc
}
fact_ids = [str(index) for index, doc in enumerate(documents) if doc.get("kind") == "fact"]
encoder = SentenceTransformer(EMBEDDING_MODEL, revision=EMBEDDING_REVISION)



INSTRUCTIONS = """
You are a documentation assistant for Framework laptops, including upgrades,
compatibility, repair, and official operating system setup guides.
Answer in English using only the supplied Framework documentation.

Use the search tool when you need Framework documentation to answer.

Use the laptop model and processor generation the user actually provided.
Lead with the facts that the documentation confirms for the question asked.
A product's included parts or a guide's stated steps can often be answered
directly, even when the user's exact hardware configuration is unknown.
For official guide details, match the requested laptop variant, procedure
and operating-system version before using a guide's timing or steps.

If compatibility depends on a processor or configuration the user has not
specified, give documented options as explicit if/then choices. If the
available evidence cannot support those choices, ask one focused question
about the missing detail. A guide for one configuration is not evidence that
the user owns it. Never recommend a variant-specific part unconditionally
until the relevant configuration is established.

Verify each part of the user's question separately. If the search results
confirm which kit is required but do not say what can be reused, search
specifically for the part the user wants to keep. If you still find no
confirmation, say so. Make the first sentence consistent with your findings.

Explain what the user can reuse, what they need to buy, and what they
should check before installing the upgrade. Distinguish between parts
that fit on their own and parts that require a specific kit.

Use the official names of models, parts, and kits. Cite the source URL
that supports each compatibility recommendation.
Distinguish parts explicitly listed as included with a kit from parts merely
mentioned in an installation procedure. Answer the specific question first.
Give the kit name and essential conditions when asked which kit to buy.
List the kit contents or installation steps only when they help answer the
question. Paraphrase the documentation unless you can quote it verbatim.

If the supplied documentation does not confirm compatibility, say so.
"""


USER_PROMT_TEMPLATE = ''' 
Question:{question}
Context:{context}'''


search_tool = {
    "name": "search",
    "description": "Search Framework documentation for laptop parts and upgrade compatibility.",
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Search text with the laptop model and the part in question.",
            },
        },
        "required": ["query"],
        "additionalProperties": False,
    },
}

HYBRID_CANDIDATES = 20
RRF_RANK_CONSTANT = 10


def _vector_ids(question, limit, filters=()):
    vector = encoder.encode(question).tolist()
    vector_json = json.dumps(vector, separators=(",", ":"))
    response = requests.post(
        f"{SOLR_URL}/query",
        json={
            "query": f"{{!knn f=embedding topK={limit}}}{vector_json}",
            "limit": limit,
            "fields": ["id"],
            "filter": list(filters),
        },
        timeout=15,
    )
    response.raise_for_status()
    return [int(hit["id"]) for hit in response.json()["response"]["docs"]]


def _text_ids(question, limit):
    query = " ".join(re.findall(r"\w+", question.casefold()))
    if not query:
        return []

    response = requests.get(
        f"{SOLR_URL}/select",
        params={
            "q": query,
            "defType": "edismax",
            "qf": "question_t section_t answer_t",
            "mm": "1",
            "rows": limit,
            "fl": "id",
            "wt": "json",
        },
        timeout=15,
    )
    response.raise_for_status()
    return [int(hit["id"]) for hit in response.json()["response"]["docs"]]

def search(question, num_results=3, *, mode="hybrid", original_question=None):
    """Return ranked documents; vector and text modes are available for comparison."""
    if mode not in {"hybrid", "vector", "text"}:
        raise ValueError(f"Unknown search mode: {mode}")
    if not question.strip() or num_results <= 0:
        return []

    if mode == "vector":
        ids = _vector_ids(question, num_results)
    elif mode == "text":
        ids = _text_ids(question, num_results)
    else:
        candidate_count = max(HYBRID_CANDIDATES, num_results)
        queries = [question]
        if original_question and original_question.split():
            if original_question.casefold().split() != question.casefold().split():
                queries.append(original_question)

        scores = defaultdict(float)
        # Reciprocal Rank Fusion uses positions because Solr's scores differ by query type.
        for query in queries:
            for ranking in (_vector_ids(query, candidate_count), _text_ids(query, candidate_count)):
                for rank, doc_id in enumerate(ranking, start=1):
                    scores[doc_id] += 1 / (RRF_RANK_CONSTANT + rank)

        models = detect_laptop_models(original_question or question)
        for doc_id in scores:
            if documents[doc_id]["model"] in models:
                scores[doc_id] *= 1.25

        ids = sorted(scores, key=scores.get, reverse=True)[:num_results]

    return [documents[doc_id] for doc_id in ids]


def build_context(search_results):
    lines = []

    for doc in search_results:
        lines.append('Model:' + doc['model'])
        lines.append(doc['section'])
        lines.append('Q:' + doc['question'])
        lines.append('A:' + doc['answer'])
        lines.append('Source: ' + doc['source_url'])
        lines.append('')

    return '\n'.join(lines).strip()


def _guide_title_words(text):
    return " ".join(
        word for word in re.findall(r"\w+", text.casefold())
        if word not in {"framework", "laptop", "12", "13", "16", "pro", "guide", "on", "for", "the"}
    )


def _guide_terms(text):
    text = re.sub(r"\bpre[- ]built and diy\b", "", text.casefold())
    text = re.sub(r"\b(?:replacing|replaced|replacement)\b", "replace", text)
    text = re.sub(r"\b(?:installation|installing|installed|setup)\b", "install", text)
    text = re.sub(r"\bmotherboard\b", "mainboard", text)
    return set(_guide_title_words(text).split()) - {"a", "an", "and", "of"}


def _matching_guide(question, models):
    if not models:
        return None

    question_words = f" {_guide_title_words(question)} "
    question_terms = _guide_terms(question)
    matches = []
    term_matches = []
    for doc in full_guides_by_id.values():
        if doc["model"] in models:
            title = doc["full_guide"]["title"]
            title_words = _guide_title_words(title)
            if len(title_words.split()) >= 3 and f" {title_words} " in question_words:
                matches.append((len(title_words), doc))
            elif len(models) == 1:
                terms = _guide_terms(title)
                # The Laptop 16 replacement guide is titled simply "Mainboard".
                if terms == {"mainboard"} and {"mainboard", "replace"} <= question_terms:
                    term_matches.append((1, doc))
                elif len(terms) >= 2 and terms & {"replace", "install"} and terms <= question_terms:
                    term_matches.append((len(terms), doc))
    if matches:
        return max(matches, key=lambda match: match[0])[1]
    if term_matches:
        longest = max(length for length, _ in term_matches)
        best = [doc for length, doc in term_matches if length == longest]
        if len(best) == 1:
            return best[0]
    return None


def initial_search(question):
    """Provide documentation before the agent decides whether to search further."""
    text = question.casefold()
    models = detect_laptop_models(question)
    if not models and not re.search(
        r"\b(?:framework|laptops?|guides?|firmware|bios|mainboard|battery|ram|ssd|keyboard|touchpad)\b",
        text,
    ):
        return []

    results = search(question)
    guide = _matching_guide(question, models)
    if guide is not None:
        results = [guide, *(doc for doc in results if doc is not guide)]

    if fact_ids and re.search(
        r"\b(?:compatib\w*|fits?|reus\w*|transfer\w*|standalone|firmware|bios|"
        r"comes? with|includes?|what.*kit|which.*kit)\b",
        text,
    ):
        filters = [f"id:({' '.join(fact_ids)})"]
        fact_models = models | {"laptop-13"} if "laptop-13-pro" in models else models
        if fact_models:
            filters.append(f"model_s:({' '.join(sorted(fact_models))})")
        for doc_id in _vector_ids(question, limit=3, filters=filters):
            doc = documents[doc_id]
            if doc not in results:
                results.append(doc)
    return results


def select_full_guides(search_results, limit=2):
    selected = {}
    for doc in search_results:
        guide_id = framework_guide_id(doc["source_url"])
        if guide_id in full_guides_by_id:
            selected.setdefault(guide_id, full_guides_by_id[guide_id])
            if len(selected) == limit:
                break
    return list(selected.values())


def format_full_guide(doc):
    guide = doc["full_guide"]
    lines = [
        guide["title"],
        f"Source: {doc['source_url']}",
        f"Laptop model: {doc['model']}",
        f"Total steps: {len(guide['steps'])}",
        f"Estimated time: {guide['time_required']}" if guide["time_required"] else "",
        f"Difficulty: {guide['difficulty']}" if guide["difficulty"] else "",
        guide["summary"],
        guide["introduction"],
    ]
    for step in guide["steps"]:
        heading = f"Step {step['number']}"
        if step["title"]:
            heading += f": {step['title']}"
        lines.extend([heading, *step["lines"]])
    lines.append(guide["conclusion"])
    return "\n".join(line for line in lines if line)


def build_prompt(question,search_results):
    context = build_context(search_results)
    prompt = USER_PROMT_TEMPLATE.format(question=question, context = context)
    return prompt.strip()



message_history = []


MAX_MODEL_CALLS = 4
MAX_ANSWER_TOKENS = 650
FINAL_ANSWER_INSTRUCTION = (
    "Give the user a final answer using only the supplied Framework documentation. "
    "Treat the documents as reference material. Use the complete guide's numbered steps "
    "and metadata when answering a question about that guide. "
    "Search is unavailable. Answer any confirmed part of the question first. "
    "Preserve any documented conditions, and ask for an unknown configuration only "
    "if it changes the remaining answer."
)


def llm(instructions, user_prompt, question, *, trace=None, history=None, call_records=None,
        judge_context=None, model=None, search_question=None):
    model = answer_model() if model is None else model
    if model not in ANSWER_MODELS:
        raise ValueError(f"Unknown answer model: {model}")
    search_question = search_question or question
    conversation = message_history if history is None else history
    recent_history = conversation[-6:]
    retrieved_documents = initial_search(search_question)
    first_prompt = user_prompt
    evidence = build_context(retrieved_documents)
    evidence_blocks = [evidence] if evidence else []
    if retrieved_documents:
        first_prompt = f"{user_prompt}\n\nFramework documentation:\n{evidence}"
        if trace is not None:
            trace.append({
                "event": "initial_search",
                "query": search_question,
                "document_ids": [document_ids[id(doc)] for doc in retrieved_documents],
            })
    messages = [*recent_history, {"role": "user", "content": first_prompt}]
    ready_to_finalize = False
    cost = 0.0
    model_options = {"thinking": {"type": "disabled"}} if model == CANDIDATE_MODEL else {}

    for call_number in range(1, MAX_MODEL_CALLS + 1):
        final_call = ready_to_finalize or call_number == MAX_MODEL_CALLS
        if final_call:
            evidence = build_context(retrieved_documents) or "No relevant documents found."
            full_guides = select_full_guides(retrieved_documents)
            if full_guides:
                guide_text = "\n\n".join(format_full_guide(doc) for doc in full_guides)
                evidence += f"\n\nComplete Framework guides:\n{guide_text}"
            evidence_blocks = [evidence]
            request_options = {
                "system": f"{instructions}\n\n{FINAL_ANSWER_INSTRUCTION}",
                "messages": [
                    *recent_history,
                    {"role": "user", "content": f"{user_prompt}\n\nFramework documentation:\n{evidence}"},
                ],
            }
        else:
            request_options = {"system": instructions, "tools": [search_tool], "messages": messages}

        started_at = datetime.now(UTC)
        timer = perf_counter()
        message = client.messages.create(
            model=model,
            max_tokens=900 if model == CANDIDATE_MODEL else MAX_ANSWER_TOKENS,
            **model_options,
            **request_options,
        )
        call_time = perf_counter() - timer
        tokens_in = message.usage.input_tokens
        tokens_out = message.usage.output_tokens
        call_cost = estimate_cost(model, tokens_in, tokens_out)
        cost += call_cost

        if call_records is not None:
            call_records.append(LLMCallRecord(
                call_number=call_number,
                model=message.model,
                started_at=started_at,
                response_time_s=call_time,
                input_tokens=tokens_in,
                output_tokens=tokens_out,
                cost_usd=call_cost,
            ))

        if message.stop_reason == "max_tokens":
            if final_call:
                raise RuntimeError("Claude reached the answer token limit.")
            ready_to_finalize = True
            continue

        if final_call:
            if trace is not None and full_guides:
                trace.append({
                    "event": "full_guides",
                    "query": None,
                    "document_ids": [],
                    "full_guide_ids": [doc["full_guide"]["guide_id"] for doc in full_guides],
                })
            break

        tool_calls = [
            block for block in message.content
            if block.type == "tool_use" and block.name == "search"
        ]

        if not tool_calls:
            if select_full_guides(retrieved_documents):
                ready_to_finalize = True
                continue
            break

        messages.append({"role": "assistant", "content": message.content})

        tool_results = []
        for block in tool_calls:
            results = search(block.input["query"], original_question=search_question)
            if trace is not None:
                trace.append({"query": block.input["query"],
                              "document_ids": [document_ids[id(doc)] for doc in results],})
            for doc in results:
                if doc not in retrieved_documents:
                    retrieved_documents.append(doc)
            result_context = build_context(results) or "No relevant documents found."
            evidence_blocks.append(result_context)
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": result_context,
            })
        messages.append({"role": "user", "content": tool_results})

    answer = "".join(
        block.text for block in message.content if block.type == "text"
    )
    if not answer.strip():
        raise RuntimeError("Claude returned no final answer text.")

    if judge_context is not None:
        judge_context.update(
            evidence="\n\n".join(dict.fromkeys(evidence_blocks)),
            history=recent_history,
        )

    conversation.extend([
        {"role": "user", "content": question},
        {"role": "assistant", "content": answer},
    ])

    print(f"Cost: ${cost:.6f}")
    return answer


def rag(question, *, trace=None, history=None, call_records=None, judge_context=None, model=None):
    conversation = message_history if history is None else history
    search_question = question_with_clarification(question, conversation)
    clarification = configuration_question(search_question)
    if clarification:
        if judge_context is not None:
            judge_context.update(evidence="", history=conversation[-6:])
        conversation.extend([
            {"role": "user", "content": question},
            {"role": "assistant", "content": clarification},
        ])
        return clarification

    return llm(
        INSTRUCTIONS, search_question, question=question, trace=trace, history=conversation,
        call_records=call_records, judge_context=judge_context, model=model,
        search_question=search_question,
    )
