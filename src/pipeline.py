from src.retrieval.retriever import retrieve_for_question
from src.generation.context_builder import build_context
from src.generation.llm import generate_answer, is_decline


def answer_question(question):
    docs = retrieve_for_question(question)
    answer = generate_answer(question, build_context(docs))

    if not answer:
        return {"answer": "No answer was returned. Please try again.", "sources": []}
    if is_decline(answer):
        return {"answer": answer, "sources": []}

    # prefer documents the answer names; otherwise show everything retrieved
    cited = [d for d in docs if d["metadata"]["source"] in answer] or docs

    sources, seen = [], set()
    for d in cited:
        m = d["metadata"]
        key = (m["source"], str(m["page"]))
        if key in seen:
            continue
        seen.add(key)
        sources.append({
            "source": key[0],
            "page": key[1],
            "snippet": d["text"][:200],
            "machine_extracted": bool(m.get("machine_extracted", False)),
        })

    return {"answer": answer, "sources": sources}