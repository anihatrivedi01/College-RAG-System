from src.embeddings.embedder import create_embeddings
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
        n_results=8,
        where={"source": "test_copy_unfair.pdf"},
    )
    print("\n", q)
    for doc, meta, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0]):
        kind = "AUTO" if str(meta["chunk_id"]).startswith("scan_") else "raw "
        print(f"   {kind}  dist={dist:.3f}  #{meta['chunk_id']}  {doc[:70]!r}")