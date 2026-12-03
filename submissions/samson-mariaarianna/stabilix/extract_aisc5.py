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

def safe_float(v, default=0.0):
    try:
        return float(v) if v is not None else default
    except (ValueError, TypeError):
        return default

w_shapes = []
hss_shapes = []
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
    
    area = safe_float(row[col_map['area']])
    Ix = safe_float(row[col_map['Ix']])
    Iy = safe_float(row[col_map['Iy']])
    Iz = safe_float(row[col_map['Iz']])
    J = safe_float(row[col_map['J']])
    Sx = safe_float(row[col_map['Sx']])
    Sy = safe_float(row[col_map['Sy']])
    depth = safe_float(row[col_map['depth']])
    bf = safe_float(row[col_map['bf']])
    tw = safe_float(row[col_map['tw']])
    tf = safe_float(row[col_map['tf']])
    
    IN_TO_M = 0.0254
    IN2_TO_M2 = IN_TO_M ** 2
    IN4_TO_M4 = IN_TO_M ** 4
    IN3_TO_M3 = IN_TO_M ** 3
    
    props = {
        'label': label,
        'type': shape_type,
        'weight_lb_ft': row[col_map['weight']],
        'A_m2': area * IN2_TO_M2,
        'Ix_m4': Ix * IN4_TO_M4,
        'Iy_m4': Iy * IN4_TO_M4,
        'Iz_m4': Iz * IN4_TO_M4,
        'J_m4': J * IN4_TO_M4,
        'Sx_m3': Sx * IN3_TO_M3,
        'Sy_m3': Sy * IN3_TO_M3,
        'depth_m': depth * IN_TO_M,
        'bf_m': bf * IN_TO_M,
        'tw_m': tw * IN_TO_M,
        'tf_m': tf * IN_TO_M,
    }
    
    if shape_type == 'W':
        w_shapes.append(props)
    elif shape_type == 'HSS':
        hss_shapes.append(props)

wb.close()

print(f"Total rows checked: {count}")
print(f"W shapes: {len(w_shapes)}")
print(f"HSS shapes: {len(hss_shapes)}")

w_shapes_sorted = sorted(w_shapes, key=lambda x: x['A_m2'], reverse=True)
print("\n=== W SHAPES (heavy, for arch chords/floor beams) ===")
for s in w_shapes_sorted[:20]:
    print(f"  {s['label']}: A={s['A_m2']*1e4:.1f} cm^2, d={s['depth_m']*1000:.0f} mm, Ix={s['Ix_m4']*1e8:.1f} cm^4, Iy={s['Iy_m4']*1e8:.1f} cm^4, J={s['J_m4']*1e8:.2f} cm^4")

print("\n=== W SHAPES (medium, for deck/floor) ===")
w_med = [s for s in w_shapes if 0.005 < s['A_m2'] < 0.02]
w_med_sorted = sorted(w_med, key=lambda x: x['A_m2'], reverse=True)
for s in w_med_sorted[:15]:
    print(f"  {s['label']}: A={s['A_m2']*1e4:.1f} cm^2, d={s['depth_m']*1000:.0f} mm, Ix={s['Ix_m4']*1e8:.1f} cm^4, Iy={s['Iy_m4']*1e8:.1f} cm^4, J={s['J_m4']*1e8:.2f} cm^4")

print("\n=== W SHAPES (light, for bracing, A < 0.005 m^2) ===")
w_light = [s for s in w_shapes if s['A_m2'] <= 0.005]
w_light_sorted = sorted(w_light, key=lambda x: x['A_m2'], reverse=True)
for s in w_light_sorted[:15]:
    print(f"  {s['label']}: A={s['A_m2']*1e4:.1f} cm^2, d={s['depth_m']*1000:.0f} mm, Ix={s['Ix_m4']*1e8:.1f} cm^4, Iy={s['Iy_m4']*1e8:.1f} cm^4, J={s['J_m4']*1e8:.2f} cm^4")

print("\n=== HSS SHAPES (first 10) ===")
for s in hss_shapes[:10]:
    print(f"  {s['label']}: A={s['A_m2']*1e4:.1f} cm^2, Ix={s['Ix_m4']*1e8:.1f} cm^4, Iy={s['Iy_m4']*1e8:.1f} cm^4, J={s['J_m4']*1e8:.2f} cm^4")
