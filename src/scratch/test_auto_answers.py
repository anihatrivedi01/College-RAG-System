import time

from src.embeddings.embedder import create_embeddings
from src.generation.context_builder import build_context
from src.generation.llm import generate_answer
from src.retrieval.chroma_store import collection

questions = [
    "What is the punishment for carrying a mobile phone into the exam?",
    "What is the penalty for impersonation in the exam?",
    "What happens if a student forges a signature on a record book?",
]

for q in questions:
    emb = create_embeddings([q]).tolist()
    res = collection.query(
        query_embeddings=emb,
        n_results=3,
        where={"$and": [{"source": "test_copy_unfair.pdf"}, {"type": "table"}]},   # automatic chunks only
    )
    docs = [{"text": d, "metadata": m} for d, m in zip(res["documents"][0], res["metadatas"][0])]

    print("\n", q)
    print("   retrieved:", [str(m["chunk_id"]) for m in res["metadatas"][0]])
    print("   answer:", generate_answer(q, build_context(docs)))
    time.sleep(6)