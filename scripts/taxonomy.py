#!/usr/bin/env python3
"""Prototype taxonomy scan for FASTQ reads.

This is not a taxonomic database. It looks for a few fixed sequence
signatures and counts the remaining reads as unclassified.

Usage: taxonomy.py REPORT.txt READS.fastq [READS2.fastq ...]
"""

import gzip
import sys
from pathlib import Path

# Short demo signatures. A real classifier would use a reference database.
SIGNATURES = (
    ("Escherichia", "GATTACAAGGTT"),
    ("Bacillus", "TTGACAGCTAGC"),
    ("Staphylococcus", "CGTACGATCCAA"),
)


def open_fastq(path):
    if str(path).endswith(".gz"):
        return gzip.open(path, "rt")
    return open(path, "r")


def sequences(path):
    with open_fastq(path) as handle:
        while True:
            header = handle.readline()
            if header == "":
                break
            sequence = handle.readline().strip()
            plus = handle.readline()
            quality = handle.readline()
            if not header.startswith("@") or not plus.startswith("+") or quality == "":
                raise SystemExit(f"{path} is not a FASTQ file.")
            if sequence == "":
                raise SystemExit(f"{path} has an empty read.")
            yield sequence


def main():
    if len(sys.argv) < 3:
        raise SystemExit("usage: taxonomy.py REPORT.txt READS.fastq [MORE.fastq ...]")

    counts = {name: 0 for name, _signature in SIGNATURES}
    unclassified = 0
    for raw_path in sys.argv[2:]:
        for sequence in sequences(Path(raw_path)):
            matched = False
            for name, signature in SIGNATURES:
                if signature in sequence:
                    counts[name] += 1
                    matched = True
                    break
            if not matched:
                unclassified += 1

    if sum(counts.values()) + unclassified == 0:
        raise SystemExit("No reads were scanned.")

    lines = ["Taxonomy report"]
    for name, _signature in SIGNATURES:
        lines.append(f"{name}: {counts[name]}")
    lines.append(f"unclassified: {unclassified}")
    Path(sys.argv[1]).write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
