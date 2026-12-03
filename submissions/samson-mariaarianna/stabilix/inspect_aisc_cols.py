import openpyxl

from pathlib import Path
sec_file = str(Path(__file__).resolve().parent / "member_sizes" / "aisc-shapes-database-v160-2.xlsx")
wb = openpyxl.load_workbook(sec_file, read_only=True)
ws = wb['Database v16.0']

# Print header row with column indices (only non-empty)
headers = {}
for row in ws.iter_rows(min_row=1, max_row=1, values_only=True):
    for i, h in enumerate(row):
        if h is not None:
            headers[i] = str(h)
    break

print("Header columns (non-empty):")
for i in sorted(headers.keys()):
    print(f"  Col {i}: {headers[i]}")

# Print first data row with indices around key positions
print("\nFirst data row (row 2), selected columns:")
for row in ws.iter_rows(min_row=2, max_row=2, values_only=True):
    for i in range(min(140, len(row))):
        val = row[i] if i < len(row) else None
        if val is not None:
            print(f"  [{i}]: {val}")
    break

wb.close()
