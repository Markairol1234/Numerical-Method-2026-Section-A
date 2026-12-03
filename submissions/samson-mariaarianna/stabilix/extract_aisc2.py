import openpyxl

from pathlib import Path
sec_file = str(Path(__file__).resolve().parent / "member_sizes" / "aisc-shapes-database-v160-2.xlsx")
wb = openpyxl.load_workbook(sec_file, read_only=True)
ws = wb['Database v16.0']

# Column indices (0-based) - from header inspection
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

# Extract W shapes
w_shapes = []
hss_shapes = []
pipe_shapes = []

for row in ws.iter_rows(min_row=2, values_only=True):
    if row is None or len(row) <= 50:
        continue
    shape_type = row[col_map['type']]
    label = row[col_map['label']]
    if shape_type is None or label is None:
        continue
    shape_type = str(shape_type).strip()
    label = str(label).strip()
    
    try:
        area = float(row[col_map['area']]) if row[col_map['area']] is not None else 0
        Ix = float(row[col_map['Ix']]) if row[col_map['Ix']] is not None else 0
        Iy = float(row[col_map['Iy']]) if row[col_map['Iy']] is not None else 0
        Iz = float(row[col_map['Iz']]) if row[col_map['Iz']] is not None else 0
        J = float(row[col_map['J']]) if row[col_map['J']] is not None else 0
        Sx = float(row[col_map['Sx']]) if row[col_map['Sx']] is not None else 0
        Sy = float(row[col_map['Sy']]) if row[col_map['Sy']] is not None else 0
        depth = float(row[col_map['depth']]) if row[col_map['depth']] is not None else 0
        bf = float(row[col_map['bf']]) if row[col_map['bf']] is not None else 0
        tw = float(row[col_map['tw']]) if row[col_map['tw']] is not None else 0
        tf = float(row[col_map['tf']]) if row[col_map['tf']] is not None else 0
    except (ValueError, TypeError):
        continue
    
    # Convert from inches to meters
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
    elif shape_type == 'PIPE':
        pipe_shapes.append(props)

wb.close()

print(f"W shapes: {len(w_shapes)}")
print(f"HSS shapes: {len(hss_shapes)}")
print(f"Pipe shapes: {len(pipe_shapes)}")

# Print W shapes sorted by area desc
print("\n=== W SHAPES (by area desc) ===")
w_shapes_sorted = sorted(w_shapes, key=lambda x: x['A_m2'], reverse=True)
for s in w_shapes_sorted[:20]:
    print(f"  {s['label']}: A={s['A_m2']*1e4:.1f} cm^2, d={s['depth_m']*1000:.0f} mm, Ix={s['Ix_m4']*1e8:.1f} cm^4, Iy={s['Iy_m4']*1e8:.1f} cm^4, J={s['J_m4']*1e8:.2f} cm^4")

# Print lighter W shapes for bracing
print("\n=== W SHAPES (medium, A < 0.01 m^2 = 100 cm^2) ===")
w_med = [s for s in w_shapes if 0.003 < s['A_m2'] < 0.01]
w_med_sorted = sorted(w_med, key=lambda x: x['A_m2'], reverse=True)
for s in w_med_sorted[:15]:
    print(f"  {s['label']}: A={s['A_m2']*1e4:.1f} cm^2, d={s['depth_m']*1000:.0f} mm, Ix={s['Ix_m4']*1e8:.1f} cm^4, Iy={s['Iy_m4']*1e8:.1f} cm^4, J={s['J_m4']*1e8:.2f} cm^4")

print("\n=== W SHAPES (light, A < 0.003 m^2 = 30 cm^2) ===")
w_light = [s for s in w_shapes if s['A_m2'] < 0.003]
w_light_sorted = sorted(w_light, key=lambda x: x['A_m2'], reverse=True)
for s in w_light_sorted[:15]:
    print(f"  {s['label']}: A={s['A_m2']*1e4:.1f} cm^2, d={s['depth_m']*1000:.0f} mm, Ix={s['Ix_m4']*1e8:.1f} cm^4, Iy={s['Iy_m4']*1e8:.1f} cm^4, J={s['J_m4']*1e8:.2f} cm^4")

# Print some HSS
print("\n=== HSS SHAPES (first 10) ===")
for s in hss_shapes[:10]:
    print(f"  {s['label']}: A={s['A_m2']*1e4:.1f} cm^2, Ix={s['Ix_m4']*1e8:.1f} cm^4, Iy={s['Iy_m4']*1e8:.1f} cm^4, J={s['J_m4']*1e8:.2f} cm^4")
