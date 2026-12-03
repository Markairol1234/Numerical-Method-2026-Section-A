import openpyxl

from pathlib import Path
sec_file = str(Path(__file__).resolve().parent / "member_sizes" / "aisc-shapes-database-v160-2.xlsx")
wb = openpyxl.load_workbook(sec_file, read_only=True)
ws = wb['Database v16.0']

# Column indices (0-based)
col_map = {
    'type': 0,
    'label': 1,
    'weight': 4,
    'area': 5,
    'depth': 6,
    'bf': 11,
    'tw': 16,
    'tf': 19,
    'Ix': 38,
    'Iy': 42,
    'Iz': 46,
    'J': 49,
    'Sx': 40,
    'Sy': 44,
}

w_shapes = []
error_count = 0
count = 0
for row in ws.iter_rows(min_row=2, values_only=True):
    count += 1
    if row is None or len(row) <= 49:
        continue
    shape_type = row[col_map['type']]
    label = row[col_map['label']]
    if shape_type is None or label is None:
        continue
    shape_type = str(shape_type).strip()
    label = str(label).strip()
    
    vals = {}
    ok = True
    for key, idx in col_map.items():
        if key in ('type', 'label', 'weight'):
            continue
        try:
            v = row[idx]
            vals[key] = float(v) if v is not None else 0.0
        except (ValueError, TypeError) as e:
            if error_count < 5:
                print(f"  Row {count+1} ({label}): col {key}={idx} val={repr(v)} error={e}")
            error_count += 1
            ok = False
            break
    
    if not ok:
        continue
    
    IN_TO_M = 0.0254
    IN2_TO_M2 = IN_TO_M ** 2
    IN4_TO_M4 = IN_TO_M ** 4
    IN3_TO_M3 = IN_TO_M ** 3
    
    props = {
        'label': label,
        'type': shape_type,
        'weight_lb_ft': row[col_map['weight']],
        'A_m2': vals['area'] * IN2_TO_M2,
        'Ix_m4': vals['Ix'] * IN4_TO_M4,
        'Iy_m4': vals['Iy'] * IN4_TO_M4,
        'Iz_m4': vals['Iz'] * IN4_TO_M4,
        'J_m4': vals['J'] * IN4_TO_M4,
        'Sx_m3': vals['Sx'] * IN3_TO_M3,
        'Sy_m3': vals['Sy'] * IN3_TO_M3,
        'depth_m': vals['depth'] * IN_TO_M,
        'bf_m': vals['bf'] * IN_TO_M,
        'tw_m': vals['tw'] * IN_TO_M,
        'tf_m': vals['tf'] * IN_TO_M,
    }
    
    if shape_type == 'W':
        w_shapes.append(props)

wb.close()

print(f"\nTotal rows checked: {count}")
print(f"Parse errors: {error_count}")
print(f"W shapes: {len(w_shapes)}")

w_shapes_sorted = sorted(w_shapes, key=lambda x: x['A_m2'], reverse=True)
for s in w_shapes_sorted[:25]:
    print(f"  {s['label']}: A={s['A_m2']*1e4:.1f} cm^2, d={s['depth_m']*1000:.0f} mm, Ix={s['Ix_m4']*1e8:.1f} cm^4, Iy={s['Iy_m4']*1e8:.1f} cm^4, J={s['J_m4']*1e8:.2f} cm^4")
