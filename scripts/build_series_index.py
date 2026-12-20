"""Rebuild FaroINE's index of INE series for operations without tables.

    python scripts/build_series_index.py [--out PATH] [--summary FILE]

Reads INE's API (about 10 minutes) and writes src/faroine/data/series_index.sqlite, only if
the index changed. The summary file, if given, gets a one-line commit message when it did.
Run monthly by .github/workflows/series-index.yml.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import logging
import sys

from faroine.ine import IneClient
from faroine.series_index import DEFAULT_PATH, SeriesIndex, build, content_hash, stored_hash, write


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default=DEFAULT_PATH)
    parser.add_argument("--summary", help="file for a one-line commit message, written only on changes")
    args = parser.parse_args()
    logging.getLogger("httpx").setLevel(logging.WARNING)

    client = IneClient()
    try:
        tables, report = await build(client)
    finally:
        await client.aclose()

    print(f"Indexed {len(report.included)} operations: {report.series} series in {report.tables} tables.")
    for op_id, reason in sorted(report.skipped.items()):
        print(f"  left out {op_id}: {reason}")
    if not tables:
        print("Nothing indexed: INE's API may be down. Keeping the current index.", file=sys.stderr)
        return 1

    if stored_hash(args.out) == content_hash(tables):
        print("No changes since the last build.")
        return 0
    old = SeriesIndex.load(args.out)
    write(tables, args.out, dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
    old_ops = {t["op_id"] for t in old._tables.values()}
    new_ops = set(report.included)
    old_series = sum(len(t["series"]) for t in old._tables.values())
    message = (f"Update INE series index: {len(new_ops)} operations, {report.series} series "
               f"({report.series - old_series:+d})")
    if new_ops - old_ops:
        message += f"; added operations {', '.join(map(str, sorted(new_ops - old_ops)))}"
    if old_ops - new_ops:
        message += f"; removed operations {', '.join(map(str, sorted(old_ops - new_ops)))}"
    print(message)
    if args.summary:
        with open(args.summary, "w", encoding="utf-8") as f:
            f.write(message + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
