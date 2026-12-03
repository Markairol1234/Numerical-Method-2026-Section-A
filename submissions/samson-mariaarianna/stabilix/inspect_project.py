import openpyxl
import os

from pathlib import Path
base = str(Path(__file__).resolve().parent)

print("=== PROJECT STRUCTURE ===")
for root, dirs, files in os.walk(base):
    dirs[:] = [d for d in dirs if d not in ['__pycache__', 'node_modules', '.git', 'images', 'temp']]
    rel = os.path.relpath(root, base)
    depth = 0 if rel == '.' else rel.count(os.sep) + 1
    if depth <= 1 or os.sep in rel:
        print(f"  {'  ' * depth}{os.path.basename(root)}/")

print("\n=== FILES (non-Python) ===")
for root, dirs, files in os.walk(base):
    dirs[:] = [d for d in dirs if d not in ['__pycache__', 'node_modules', '.git', 'images', 'temp']]
    for f in files:
        if not f.endswith('.py'):
            full = os.path.join(root, f)
            print(f"  {os.path.relpath(full, base)} ({os.path.getsize(full)} bytes)")

print("\n=== MATERIALS ===")
mat_dir = os.path.join(base, 'materials')
if os.path.isdir(mat_dir):
    for f in os.listdir(mat_dir):
        full = os.path.join(mat_dir, f)
        print(f"  {f} ({os.path.getsize(full)} bytes)")

print("\n=== MEMBER SIZES ===")
ms_dir = os.path.join(base, 'member_sizes')
if os.path.isdir(ms_dir):
    for f in os.listdir(ms_dir):
        full = os.path.join(ms_dir, f)
        print(f"  {f} ({os.path.getsize(full)} bytes)")

print("\n=== BRIDGE DASHBOARD ===")
dash_file = os.path.join(base, 'bridge_dashboard_1.1.py')
if os.path.exists(dash_file):
    print(f"  Exists: {dash_file} ({os.path.getsize(dash_file)} bytes)")

print("\n=== CORE ===")
core_dir = os.path.join(base, 'core')
if os.path.isdir(core_dir):
    for f in os.listdir(core_dir):
        full = os.path.join(core_dir, f)
        print(f"  {f} ({os.path.getsize(full)} bytes)")

print("\n=== ANALYSIS ===")
an_dir = os.path.join(base, 'analysis')
if os.path.isdir(an_dir):
    for f in os.listdir(an_dir):
        full = os.path.join(an_dir, f)
        print(f"  {f} ({os.path.getsize(full)} bytes)")

print("\n=== REV3_GUI ===")
gui_dir = os.path.join(base, 'rev3_gui')
if os.path.isdir(gui_dir):
    for f in os.listdir(gui_dir):
        full = os.path.join(gui_dir, f)
        print(f"  {f} ({os.path.getsize(full)} bytes)")

print("\n=== RENDERING ===")
render_dir = os.path.join(base, 'rendering')
if os.path.isdir(render_dir):
    for f in os.listdir(render_dir):
        full = os.path.join(render_dir, f)
        print(f"  {f} ({os.path.getsize(full)} bytes)")

print("\n=== EDITORS ===")
edit_dir = os.path.join(base, 'editors')
if os.path.isdir(edit_dir):
    for f in os.listdir(edit_dir):
        full = os.path.join(edit_dir, f)
        print(f"  {f} ({os.path.getsize(full)} bytes)")

print("\n=== FRAME3D_ANALYSIS ===")
f3a_dir = os.path.join(base, 'frame3d_analysis')
if os.path.isdir(f3a_dir):
    for f in os.listdir(f3a_dir):
        full = os.path.join(f3a_dir, f)
        print(f"  {f} ({os.path.getsize(full)} bytes)")

print("\n=== BRIDGE_IMPORTER ===")
imp_dir = os.path.join(base, 'bridge_importer')
if os.path.isdir(imp_dir):
    for f in os.listdir(imp_dir):
        full = os.path.join(imp_dir, f)
        print(f"  {f} ({os.path.getsize(full)} bytes)")

print("\n=== BRIDGE_VIEWER ===")
bv_dir = os.path.join(base, 'bridge_viewer')
if os.path.isdir(bv_dir):
    for f in os.listdir(bv_dir):
        full = os.path.join(bv_dir, f)
        print(f"  {f} ({os.path.getsize(full)} bytes)")

print("\n=== TESTS ===")
t_dir = os.path.join(base, 'tests')
if os.path.isdir(t_dir):
    for f in os.listdir(t_dir):
        full = os.path.join(t_dir, f)
        print(f"  {f} ({os.path.getsize(full)} bytes)")

print("\n=== WORKBENCH_FILES ===")
wb_dir = os.path.join(base, 'workbench_definitions.py')
if os.path.exists(wb_dir):
    print(f"  workbench_definitions.py ({os.path.getsize(wb_dir)} bytes)")
