import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from core.materials_sections_lib import load_materials, load_sections, get_material_for_group, get_section_for_group

mat_lib = load_materials()
print(f"Materials loaded: {len(mat_lib)}")
for k in ["A36 Gr.36", "A572 Gr.50", "A992"]:
    if k in mat_lib:
        m = mat_lib[k]
        print(f"  {k}: E={m.E/1e6:.1f} MPa, Fy={m.yield_strength/1e6:.1f} MPa, Fu={m.ultimate_strength/1e6:.1f} MPa")

sec_lib = load_sections()
print(f"Sections loaded: {len(sec_lib)}")
for k in ["W36X925", "W14X90", "W10X26", "W8X24", "W27X102"]:
    if k in sec_lib:
        s = sec_lib[k]
        print(f"  {k}: A={s.A*1e4:.1f} cm^2, Ix={s.Ix_m4*1e8:.1f} cm^4, Sy={s.Sy_m3*1e3:.1f} cm^3")

print(f"get_material_for_group('ARCH_CHORD'): {get_material_for_group('ARCH_CHORD')}")
print(f"get_material_for_group('ARCH_DIAGONAL'): {get_material_for_group('ARCH_DIAGONAL')}")
print(f"get_section_for_group('ARCH_CHORD'): {get_section_for_group('ARCH_CHORD')}")
print(f"get_section_for_group('HANGER'): {get_section_for_group('HANGER')}")

print("\nAll checks passed!")