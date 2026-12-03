import openpyxl
import os

from pathlib import Path
base = str(Path(__file__).resolve().parent)

print("=" * 70)
print("=== MATERIALS (METRIC) ===")
print("=" * 70)
mat_file = os.path.join(base, 'materials', 'RISA_Materials_Library_Metric.xlsx')
wb = openpyxl.load_workbook(mat_file, read_only=True)
for sheet_name in wb.sheetnames:
    ws = wb[sheet_name]
    print(f"\n--- Sheet: {sheet_name} ({ws.max_row} rows x {ws.max_column} cols) ---")
    for row_idx, row in enumerate(ws.iter_rows(values_only=True)):
        if row_idx < 5 or row_idx == ws.max_row - 1:
            print(f"  Row {row_idx+1}: {row}")
        elif row_idx == 5:
            print(f"  ... ({ws.max_row - 6} more rows) ...")
wb.close()

print("\n" + "=" * 70)
print("=== MEMBER SIZES (AISC) ===")
print("=" * 70)
sec_file = os.path.join(base, 'member_sizes', 'aisc-shapes-database-v160-2.xlsx')
wb2 = openpyxl.load_workbook(sec_file, read_only=True)
for sheet_name in wb2.sheetnames:
    ws = wb2[sheet_name]
    print(f"\n--- Sheet: {sheet_name} ({ws.max_row} rows x {ws.max_column} cols) ---")
    for row_idx, row in enumerate(ws.iter_rows(values_only=True)):
        if row_idx < 5:
            print(f"  Row {row_idx+1}: {row}")
        elif row_idx == 5:
            print(f"  ... ({ws.max_row - 6} more rows) ...")
wb2.close()
