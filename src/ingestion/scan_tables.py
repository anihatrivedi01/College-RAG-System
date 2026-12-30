import hashlib
import json
import os
import time

import httpx                            # CHANGED: needed to catch lost connections
import pymupdf
from dotenv import load_dotenv
from google import genai
from google.genai import errors, types

from src.ingestion.table_chunks import fix_spacing

load_dotenv()
client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

MODEL = "gemini-3.5-flash"
GROUP_SIZE = 4                          # pages per Gemini call
CACHE_DIR = "data/cache/scan_tables"
PROMPT_VERSION = "v1"                   # change it when the prompt changes, so old cache entries are not reused
LAST_FAILURE = ""                       # why the most recent read_group call failed

PROMPT = """These are consecutive pages of a scanned university document, numbered 1 to {n} in the order given.
Find every DATA TABLE on them. A data table has rows and columns, where each row's cells relate to the
column headings (for example offences and their punishments, or marks per component).
A table of contents, an index, a list of terms, a signature block or ordinary paragraphs are NOT data tables.

Return JSON of the form {{"tables": [...]}}. If there is no data table, return {{"tables": []}}.
Each table is an object with:
- "title": a short title saying what the table is about (under 15 words), taken from the page where possible.
- "pages": the numbers (1 to {n}) of the pages it appears on.
- "rows": a list of objects, one per table row. Use the column headings as keys (short, lowercase, underscores).

Rules:
- A row that continues onto the next page is ONE row. Merge it.
- A heading row that spans the table (such as "Theory Courses") must not be a row of its own.
  Copy its text into every row beneath it, under the key "category".
- If a cell holds several items, use a list.
- Do not add anything that is not on the page. Write [illegible] where text cannot be read.
Return only the JSON."""

CONCISE_RULE = """
Extra rule: write each cell in concise words instead of copying long passages character for character,
but keep every number, duration, percentage, amount and condition exactly as it appears on the page."""

# (prompt, temperature): the second attempt is used only if the first is blocked or unusable
ATTEMPTS = [
    (PROMPT, 0.4),                      # temperature 0 makes RECITATION blocks more likely
    (PROMPT + CONCISE_RULE, 0.8),
]


def file_hash(pdf_path):
    with open(pdf_path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:16]


def scanned_page_numbers(doc):
    """Pages with no usable text layer (the same test document_loader uses)."""
    return [i for i, page in enumerate(doc, start=1) if len(page.get_text().strip()) <= 50]


def page_groups(numbers, size=GROUP_SIZE):
    """Split page numbers into runs of consecutive pages, then into groups of `size`."""
    groups, run = [], []
    for n in numbers:
        if run and n != run[-1] + 1:
            groups.append(run)
            run = []
        run.append(n)
    if run:
        groups.append(run)
    return [r[i:i + size] for r in groups for i in range(0, len(r), size)]


def read_group(doc, pages, fhash):
    """Ask Gemini about one group of pages. Returns the parsed reply, or None if every attempt failed."""
    global LAST_FAILURE
    LAST_FAILURE = ""

    os.makedirs(CACHE_DIR, exist_ok=True)
    key = f"{fhash}_{'-'.join(map(str, pages))}_{MODEL}_{PROMPT_VERSION}.json"
    cache_path = os.path.join(CACHE_DIR, key)

    if os.path.exists(cache_path):
        with open(cache_path, encoding="utf-8") as f:
            return json.load(f)

    images = [
        types.Part.from_bytes(
            data=doc[p - 1].get_pixmap(dpi=200).tobytes("png"),
            mime_type="image/png",
        )
        for p in pages
    ]

    failures = []
    for number, (prompt, temperature) in enumerate(ATTEMPTS, start=1):
        response = None
        for attempt in range(2):
            try:
                response = client.models.generate_content(
                    model=MODEL,
                    contents=[prompt.format(n=len(pages))] + images,
                    config=types.GenerateContentConfig(
                        temperature=temperature,
                        response_mime_type="application/json",
                    ),
                )
                break
            except (errors.APIError, httpx.HTTPError) as e:          # CHANGED: also catches lost connections
                failures.append(f"attempt {number}: API error {getattr(e, 'code', type(e).__name__)}")   # CHANGED
                time.sleep(15 * (attempt + 1))

        if response is None:
            continue

        finish = response.candidates[0].finish_reason if response.candidates else "no candidates"

        if response.text is None:
            failures.append(f"attempt {number}: no text ({finish})")
            continue

        try:
            data = json.loads(response.text)
        except json.JSONDecodeError:
            failures.append(f"attempt {number}: invalid JSON ({finish})")
            continue

        if not isinstance(data, dict) or not isinstance(data.get("tables"), list):
            failures.append(f"attempt {number}: wrong JSON shape")
            continue

        data["_attempt"] = number            # 2 means the concise-wording variant was needed
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

        time.sleep(6)                        # stay inside the free-tier rate limit
        return data

    LAST_FAILURE = "; ".join(failures)       # failed groups are not cached, so they are retried next time
    return None


def read_tables(pdf_path, report=None):
    """Return a list of tables found on the scanned pages: {"title", "pages", "rows"}."""
    doc = pymupdf.open(pdf_path)
    fhash = file_hash(pdf_path)
    tables = []

    for pages in page_groups(scanned_page_numbers(doc)):
        data = read_group(doc, pages, fhash)

        if data is None:
            if report is not None:
                report.append(f"pages {pages}: FAILED ({LAST_FAILURE}; kept ordinary OCR text only)")
            continue

        if report is not None:
            report.append(
                f"pages {pages}: {len(data['tables'])} table(s) found (attempt {data.get('_attempt', '?')})"
            )

        for t in data["tables"]:
            if not isinstance(t, dict):                              # CHANGED: skip malformed entries
                continue
            rows = [r for r in (t.get("rows") or []) if isinstance(r, dict) and r]      # CHANGED: handles null
            if not rows:
                continue
            real_pages = sorted({
                pages[p - 1] for p in (t.get("pages") or [])         # CHANGED: handles null
                if isinstance(p, int) and 1 <= p <= len(pages)
            }) or pages
            tables.append({
                "title": str(t.get("title") or "Table"),
                "pages": real_pages,
                "rows": rows,
            })

    doc.close()
    return tables


def row_text(title, row):
    pairs = []
    for key, value in row.items():
        if value in (None, "", []):
            continue
        if isinstance(value, list):
            value = "; ".join(str(v) for v in value)
        pairs.append(f"{str(key).replace('_', ' ').title()}: {str(value).rstrip('.')}")
    return fix_spacing(f"{title.rstrip('.')}. Table row. " + ". ".join(pairs) + ".")


def split_row(row):
    """One row per item of the longest list cell. The item comes first, then the other cells."""
    list_keys = [k for k, v in row.items() if isinstance(v, list) and len(v) > 1]
    if not list_keys:
        return [row]
    key = max(list_keys, key=lambda k: len(row[k]))
    base = {k: v for k, v in row.items() if k != key}
    return [{key: item, **base} for item in row[key]]


def extract_scanned_tables(pdf_path, source, report=None):
    """One chunk per table row, flagged as machine extracted."""
    chunks = []
    for t_index, table in enumerate(read_tables(pdf_path, report)):
        first, last = table["pages"][0], table["pages"][-1]
        label = str(first) if first == last else f"{first}-{last}"
        for r_index, row in enumerate(table["rows"]):
            for s_index, sub in enumerate(split_row(row)):
                chunks.append({
                    "text": row_text(table["title"], sub),
                    "metadata": {
                        "source": source,
                        "page": label,
                        "chunk_id": f"scan_p{first}_t{t_index}_r{r_index}_{s_index}",
                        "type": "table",
                        "machine_extracted": True,
                    },
                })
    return chunks