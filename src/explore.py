import csv
import io
from pathlib import Path

if __package__:
    from .load_to_db import DEFAULT_CSV, FIELDS
else:
    from load_to_db import DEFAULT_CSV, FIELDS


def explore_data(csv_path=DEFAULT_CSV):
    raw_bytes = Path(csv_path).read_bytes()
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw_bytes.decode("latin-1")

    reader = csv.reader(io.StringIO(text, newline=""))
    header = next(reader, [])
    missing = [0] * len(header)
    preview = []
    row_count = 0

    for row in reader:
        if not row:
            continue
        row_count += 1
        if len(preview) < 5:
            preview.append(row)
        for index in range(len(header)):
            if index >= len(row) or not row[index].strip():
                missing[index] += 1

    print(f"Shape: ({row_count:,} rows, {len(header)} columns)")
    print("\nFirst 5 rows:")
    print(", ".join(header))
    for row in preview:
        print(", ".join(row))

    print("\nColumns (expected type | missing values):")
    for column, blank_count in zip(header, missing):
        expected = FIELDS.get(column)
        type_name = expected.__name__ if expected else "unknown"
        print(f"  {column:<20} {type_name:<8} {blank_count}")


if __name__ == "__main__":
    explore_data()
