import openpyxl

from pathlib import Path
sec_file = str(Path(__file__).resolve().parent / "member_sizes" / "aisc-shapes-database-v160-2.xlsx")
wb = openpyxl.load_workbook(sec_file, read_only=True)
ws = wb['Database v16.0']

# Print header row with column indices
for row in ws.iter_rows(min_row=1, max_row=1, values_only=True):
    for i, h in enumerate(row):
        if h is not None:
            print(f"  Col {i+1}: {h}")

wb.close()
