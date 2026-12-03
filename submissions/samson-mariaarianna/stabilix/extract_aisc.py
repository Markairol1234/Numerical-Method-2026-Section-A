import openpyxl

from pathlib import Path
sec_file = str(Path(__file__).resolve().parent / "member_sizes" / "aisc-shapes-database-v160-2.xlsx")
wb = openpyxl.load_workbook(sec_file, read_only=True)
ws = wb['Database v16.0']

# Get headers
headers = []
for row in ws.iter_rows(min_row=1, max_row=1, values_only=True):
    headers = [str(h) if h else f'Col_{i}' for i, h in enumerate(row)]
    break

# Column indices (0-based) for key properties
col_map = {}
for i, h in enumerate(headers):
    if h == 'Type': col_map['type'] = i
    elif h == 'EDI_Std_Nomenclature': col_map['label'] = i
    elif h == 'W': col_map['weight'] = i
    elif h == 'A': col_map['area'] = i
    elif h == 'Ix': col_map['Ix'] = i
    elif h == 'Iy': col_map['Iy'] = i
    elif h == 'Iz': col_map['Iz'] = i
    elif h == 'J': col_map['J'] = i
    elif h == 'Sx': col_map['Sx'] = i
    elif h == 'Sy': col_map['Sy'] = i
    elif h == 'd': col_map['depth'] = i
    elif h == 'bf': col_map['bf'] = i
    elif h == 'tw': col_map['tw'] = i
    elif h == 'tf': col_map['tf'] = i
    elif h == 'rx': col_map['rx'] = i
    elif h == 'ry': col_map['ry'] = i

print("Column map:", col_map)

# Extract W shapes
w_shapes = []
hss_shapes = []
pipe_shapes = []
angle_shapes = []

for row in ws.iter_rows(min_row=2, values_only=True):
    if row is None or len(row) <= max(col_map.values()):
        continue
    shape_type = row[col_map.get('type', 0)]
    label = row[col_map.get('label', 1)]
    if shape_type is None or label is None:
        continue
    shape_type = str(shape_type).strip()
    label = str(label).strip()
    
    try:
        area = float(row[col_map['area']]) if col_map.get('area') is not None and row[col_map['area']] is not None else 0
        Ix = float(row[col_map['Ix']]) if col_map.get('Ix') is not None and row[col_map['Ix']] is not None else 0
        Iy = float(row[col_map['Iy']]) if col_map.get('Iy') is not None and row[col_map['Iy']] is not None else 0
        Iz = float(row[col_map['Iz']]) if col_map.get('Iz') is not None and row[col_map['Iz']] is not None else 0
        J = float(row[col_map['J']]) if col_map.get('J') is not None and row[col_map['J']] is not None else 0
        Sx = float(row[col_map['Sx']]) if col_map.get('Sx') is not None and row[col_map['Sx']] is not None else 0
        Sy = float(row[col_map['Sy']]) if col_map.get('Sy') is not None and row[col_map['Sy']] is not None else 0
        depth = float(row[col_map['depth']]) if col_map.get('depth') is not None and row[col_map['depth']] is not None else 0
        bf = float(row[col_map['bf']]) if col_map.get('bf') is not None and row[col_map['bf']] is not None else 0
        tw = float(row[col_map['tw']]) if col_map.get('tw') is not None and row[col_map['tw']] is not None else 0
        tf = float(row[col_map['tf']]) if col_map.get('tf') is not None and row[col_map['tf']] is not None else 0
    except (ValueError, TypeError):
        continue
    
    # Convert from inches to meters (AISC is in imperial)
    IN_TO_M = 0.0254
    IN2_TO_M2 = IN_TO_M ** 2
    IN4_TO_M4 = IN_TO_M ** 4
    
    props = {
        'label': label,
        'type': shape_type,
        'A_m2': area * IN2_TO_M2,
        'Ix_m4': Ix * IN4_TO_M4,
        'Iy_m4': Iy * IN4_TO_M4,
        'Iz_m4': Iz * IN4_TO_M4,
        'J_m4': J * IN4_TO_M4,
        'Sx_m3': Sx * IN_TO_M ** 3,
        'Sy_m3': Sy * IN_TO_M ** 3,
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
    elif shape_type == 'L':
        angle_shapes.append(props)

wb.close()

print(f"\nW shapes: {len(w_shapes)}")
print(f"HSS shapes: {len(hss_shapes)}")
print(f"Pipe shapes: {len(pipe_shapes)}")
print(f"Angle shapes: {len(angle_shapes)}")

# Print some W shapes sorted by weight
print("\n=== W SHAPES (sorted by weight desc) ===")
w_shapes_sorted = sorted(w_shapes, key=lambda x: x['A_m2'], reverse=True)
for s in w_shapes_sorted[:15]:
    print(f"  {s['label']}: A={s['A_m2']*1e4:.1f} cm^2, d={s['depth_m']*1000:.0f} mm, Ix={s['Ix_m4']*1e8:.1f} cm^4, Iy={s['Iy_m4']*1e8:.1f} cm^4, J={s['J_m4']*1e8:.1f} cm^4")

# Print some lighter W shapes
print("\n=== W SHAPES (lighter, for bracing) ===")
w_light = [s for s in w_shapes if s['A_m2'] < 0.005]  # less than 50 cm^2
w_light_sorted = sorted(w_light, key=lambda x: x['A_m2'], reverse=True)
for s in w_light_sorted[:15]:
    print(f"  {s['label']}: A={s['A_m2']*1e4:.1f} cm^2, d={s['depth_m']*1000:.0f} mm, Ix={s['Ix_m4']*1e8:.1f} cm^4, Iy={s['Iy_m4']*1e8:.1f} cm^4, J={s['J_m4']*1e8:.1f} cm^4")
