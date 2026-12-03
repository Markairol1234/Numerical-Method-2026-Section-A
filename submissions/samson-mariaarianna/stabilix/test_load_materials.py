from core.materials_sections_lib import load_materials
mat_lib = load_materials()
print(f'Materials loaded: {len(mat_lib)}')
for k in list(mat_lib.keys())[:3]:
    print(f"  {k}: E={mat_lib[k].E:.2e} Pa")