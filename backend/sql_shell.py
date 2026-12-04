"""Interactive SQL shell for InterviewFlow local SQLite database."""

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "interviewflow_local.db"


def print_rows(cursor: sqlite3.Cursor) -> None:
    rows = cursor.fetchall()
    if cursor.description:
        headers = [d[0] for d in cursor.description]
        print(" | ".join(headers))
        print("-" * max(20, len(" | ".join(headers))))
    if not rows:
        print("(0 rows)")
        return
    for row in rows:
        print(" | ".join(str(v) for v in row))
    print(f"({len(rows)} rows)")


def main() -> None:
    conn = sqlite3.connect(DB_PATH)
    print(f"Connected to {DB_PATH}")
    print("Paste any SQL query ending with ';' (or type 'tables' or 'exit').\n")

    buffer = []
    while True:
        try:
            line = input("sql> " if not buffer else "...> ")
        except (EOFError, KeyboardInterrupt):
            print("\nBye!")
            break

        stripped = line.strip()
        if not buffer and stripped.lower() in {"exit", "quit", ".exit", ".quit"}:
            break
        if not buffer and stripped.lower() in {"tables", "show tables", "show tables;"}:
            cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name;")
            print_rows(cur)
            print()
            continue

        buffer.append(line)
        joined = "\n".join(buffer)
        if sqlite3.complete_statement(joined):
            try:
                cur = conn.execute(joined)
                if cur.description:
                    print_rows(cur)
                else:
                    conn.commit()
                    print(f"OK ({cur.rowcount} rows affected)")
            except Exception as exc:
                print(f"SQL Error: {exc}")
            print()
            buffer.clear()


if __name__ == "__main__":
    main()
