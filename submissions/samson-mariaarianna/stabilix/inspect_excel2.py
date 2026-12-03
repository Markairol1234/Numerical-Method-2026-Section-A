import openpyxl
import os

from pathlib import Path
base = str(Path(__file__).resolve().parent)

print("=" * 70)
print("=== MATERIALS (METRIC) - ALL MATERIALS SHEET ===")
print("=" * 70)
mat_file = os.path.join(base, 'materials', 'RISA_Materials_Library_Metric.xlsx')
wb = openpyxl.load_workbook(mat_file, read_only=True)

# Print all materials sheets
for sheet_name in wb.sheetnames:
    ws = wb[sheet_name]
    if sheet_name == 'All Materials':
        print(f"\n--- Sheet: {sheet_name} ({ws.max_row} rows x {ws.max_column} cols) ---")
        for row_idx, row in enumerate(ws.iter_rows(values_only=True)):
            row_str = []
            for cell in row:
                if cell is None:
                    row_str.append('')
                else:
                    s = str(cell)
                    # Remove non-ASCII chars for safe printing
                    row_str.append(s.encode('ascii', 'replace').decode('ascii'))
            print(f"  Row {row_idx+1}: {row_str}")
wb.close()

print("\n" + "=" * 70)
print("=== MEMBER SIZES (AISC) - Database v16.0 ===")
print("=" * 70)
sec_file = os.path.join(base, 'member_sizes', 'aisc-shapes-database-v160-2.xlsx')
wb2 = openpyxl.load_workbook(sec_file, read_only=True)
ws = wb2['Database v16.0']
print(f"Sheet: Database v16.0 ({ws.max_row} rows x {ws.max_column} cols)")
# Get header row
headers = []
for row in ws.iter_rows(min_row=1, max_row=1, values_only=True):
    headers = [str(h).encode('ascii', 'replace').decode('ascii') if h else '' for h in row]
print(f"Headers: {headers}")
# Print first 20 data rows
for row_idx, row in enumerate(ws.iter_rows(min_row=2, max_row=25, values_only=True)):
    row_str = []
    for cell in row:
        if cell is None:
            row_str.append('')
        else:
            s = str(cell)
            row_str.append(s.encode('ascii', 'replace').decode('ascii'))
    print(f"  Row {row_idx+2}: {row_str}")
wb2.close()
