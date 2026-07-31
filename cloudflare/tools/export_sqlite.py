#!/usr/bin/env python3
"""Export the legacy SQLite data as D1-compatible SQL without exporting sessions."""

import argparse
import sqlite3
from pathlib import Path


def quote(value):
    if value is None:
        return "NULL"
    if isinstance(value, (int, float)):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("database", nargs="?", default=Path(__file__).parents[2] / "jobs.db", type=Path)
    args = parser.parse_args()
    connection = sqlite3.connect(args.database)
    connection.row_factory = sqlite3.Row
    tables = ("jobs", "scrape_runs", "users", "applications")
    for table in tables:
        columns = [row[1] for row in connection.execute(f"PRAGMA table_info({table})")]
        where = " WHERE status != 'running'" if table == "scrape_runs" else ""
        rows = connection.execute(f"SELECT * FROM {table}{where}")
        for row in rows:
            values = ",".join(quote(row[column]) for column in columns)
            print(f"INSERT OR REPLACE INTO {table}({','.join(columns)}) VALUES({values});")


if __name__ == "__main__":
    main()
