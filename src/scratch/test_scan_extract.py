import sys

from src.ingestion.scan_tables import read_tables

report = []
tables = read_tables(sys.argv[1], report)

print("Groups:")
for line in report:
    print("  ", line)

print("\nTables found:", len(tables))
for i, t in enumerate(tables):
    print(f"\n[{i}] {t['title']}   pages {t['pages']}   {len(t['rows'])} rows")
    for row in t["rows"]:
        print("   ", row)