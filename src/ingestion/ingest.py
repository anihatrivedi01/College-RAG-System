import os
import re

from src.embeddings.embedder import create_embeddings
from src.ingestion.auto_tables import extract_tables_from_pdf
from src.ingestion.chunker import chunk_text
from src.ingestion.document_loader import extract_text_from_pdf
from src.ingestion.scan_tables import extract_scanned_tables
from src.ingestion.table_chunks import load_manual_chunks, load_table_chunks
from src.ingestion.table_jobs import TABLE_JOBS
from src.retrieval.chroma_store import add_documents, collection

RAW_DIR = "data/raw"
HAND_CHECKED = {job["source"] for job in TABLE_JOBS}
OVERLAP_LIMIT = 0.85      # drop a raw chunk when this share of its words is already in the table chunks


def words(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def pages_of(chunk):
    lo, _, hi = str(chunk["metadata"]["page"]).partition("-")
    return range(int(lo), int(hi or lo) + 1)


def drop_table_duplicates(chunks, table_chunks):
    """Drop raw chunks that only repeat an extracted table. Paragraphs on the same page are kept."""
    vocab = {}
    for t in table_chunks:
        for page in pages_of(t):
            vocab.setdefault(page, set()).update(words(t["text"]))

    kept = []
    for c in chunks:
        page_vocab = vocab.get(c["metadata"]["page"])
        if page_vocab:
            w = words(c["text"])
            share = sum(x in page_vocab for x in w) / max(len(w), 1)
            action = "DROP" if share >= OVERLAP_LIMIT else "keep"
            print(f"    {action} page {c['metadata']['page']} #{c['metadata']['chunk_id']} overlap {share:.2f}")
            if action == "DROP":
                continue
        kept.append(c)
    return kept


def make_id(chunk):
    m = chunk["metadata"]
    return f"{m['source']}_{m['page']}_{m['chunk_id']}"


def main():
    everything = []

    for filename in sorted(os.listdir(RAW_DIR)):
        if not filename.lower().endswith(".pdf"):
            continue

        pdf_path = os.path.join(RAW_DIR, filename)
        pages = extract_text_from_pdf(pdf_path)
        chunks = chunk_text(pages, source=filename)

        auto = []
        if filename not in HAND_CHECKED:
            report = []
            auto = extract_tables_from_pdf(pdf_path, filename, report)
            auto += extract_scanned_tables(pdf_path, filename, report)
            for line in report:
                print("   ", line)
            chunks = drop_table_duplicates(chunks, auto)

        print(f"{filename}: {len(pages)} pages, {len(chunks)} chunks, {len(auto)} automatic table chunks")
        everything += chunks + auto

    extra = load_table_chunks() + load_manual_chunks()
    print(f"table/manual chunks: {len(extra)}")
    everything += extra

    if not everything:
        raise SystemExit("No chunks were produced. The existing index was left unchanged.")

    # the old index is only cleared once all the new data is ready
    embeddings = create_embeddings([c["text"] for c in everything])
    existing = collection.get()["ids"]
    if existing:
        collection.delete(ids=existing)
    add_documents(everything, embeddings, [make_id(c) for c in everything])

    print("\nTotal chunks in collection:", collection.count())


if __name__ == "__main__":
    main()