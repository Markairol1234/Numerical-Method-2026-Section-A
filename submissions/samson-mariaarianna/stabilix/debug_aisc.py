import openpyxl

from pathlib import Path
sec_file = str(Path(__file__).resolve().parent / "member_sizes" / "aisc-shapes-database-v160-2.xlsx")
wb = openpyxl.load_workbook(sec_file, read_only=True)
ws = wb['Database v16.0']

# Debug: print first 5 data rows
print("First 5 data rows (col 0-5):")
for i, row in enumerate(ws.iter_rows(min_row=2, max_row=6, values_only=True)):
    vals = []
    for j in range(min(6, len(row))):
        v = row[j]
        vals.append(repr(v) if v is not None else 'None')
    print(f"  Row {i+2}: {vals}")

wb.close()
