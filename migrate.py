"""Run ONCE on your computer to copy hinara_kova.db into the online database."""
import os, sqlite3
os.environ["DATABASE_URL"] = input("Paste DATABASE_URL: ").strip()
from app import run, setup

setup()
old = sqlite3.connect("file:hinara_kova.db?mode=ro", uri=True)
for table in ["workers", "production", "attendance", "history"]:
    rows = old.execute(f"SELECT * FROM {table}").fetchall()
    for row in rows:
        marks = ",".join("?" * len(row))
        run(f"INSERT INTO {table} VALUES ({marks}) ON CONFLICT DO NOTHING", row)
    print(table, len(rows), "rows copied")
for table, col in [("production", "order_id"), ("history", "id")]:
    run(f"SELECT setval(pg_get_serial_sequence('{table}','{col}'), "
        f"COALESCE(MAX({col}),0)+1, false) FROM {table}")
print("Done")
