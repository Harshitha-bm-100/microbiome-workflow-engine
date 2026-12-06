#!/usr/bin/env python3
"""Count reads and bases in one or more FASTQ files.

Usage: qc_fastq.py REPORT.txt READS.fastq [READS2.fastq ...]
"""

import gzip
import sys
from pathlib import Path


def open_fastq(path):
    if str(path).endswith(".gz"):
        return gzip.open(path, "rt")
    return open(path, "r")


def count_reads(path):
    reads = 0
    bases = 0
    with open_fastq(path) as handle:
        while True:
            header = handle.readline()
            if header == "":
                break
            sequence = handle.readline()
            plus = handle.readline()
            quality = handle.readline()
            if not header.startswith("@") or not plus.startswith("+") or quality == "":
                raise SystemExit(f"{path} is not a FASTQ file.")
            reads += 1
            bases += len(sequence.strip())
    if reads == 0:
        raise SystemExit(f"{path} has no reads.")
    return reads, bases


def main():
    if len(sys.argv) < 3:
        raise SystemExit("usage: qc_fastq.py REPORT.txt READS.fastq [MORE.fastq ...]")

    report_path = Path(sys.argv[1])
    lines = ["QC report"]
    total_reads = 0
    total_bases = 0
    for raw_path in sys.argv[2:]:
        path = Path(raw_path)
        reads, bases = count_reads(path)
        total_reads += reads
        total_bases += bases
        lines.append(f"{path.name}: {reads} reads, {bases} bases")
    lines.append(f"total: {total_reads} reads, {total_bases} bases")
    report_path.write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
