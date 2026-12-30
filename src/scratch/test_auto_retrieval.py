from src.retrieval.retriever import retrieve_for_question

questions = [
    "What is the punishment for carrying a mobile phone into the exam?",
    "What is the penalty for impersonation in the exam?",
    "What happens if a student forges a signature on a record book?",
]

for q in questions:
    print("\n", q)
    for d in retrieve_for_question(q):
        m = d["metadata"]
        print(f"   {m['source']}  p{m['page']}  #{m['chunk_id']}")