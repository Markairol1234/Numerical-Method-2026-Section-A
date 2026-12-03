import re

with open(r'c:\Users\user\Desktop\_1Final Project\core\structural_model.py', 'r') as f:
    lines = f.readlines()

# Fix the indentation issues
# Line 109: class Node: already has 4 spaces - ok
# Line 110: def set_coords needs 8 spaces (currently has 0)
# Line 117: class Member: needs 4 spaces (currently has 0)
# Lines 118-125: Member attributes need 8 spaces (currently have 4)

new_lines = []
for i, line in enumerate(lines):
    line_num = i + 1
    if line_num == 110:  # def set_coords line
        # Add 8 spaces of indentation (4 for class + 4 for method)
        new_lines.append('        ' + line.lstrip())
    elif line_num == 117:  # class Member: line
        # Add 4 spaces of indentation
        new_lines.append('    ' + line.lstrip())
    elif line_num >= 118 and line_num <= 125:  # Member attributes
        # Add 8 spaces of indentation (4 for class + 4 for attributes)
        new_lines.append('        ' + line.lstrip())
    else:
        new_lines.append(line)

with open(r'c:\Users\user\Desktop\_1Final Project\core\structural_model.py', 'w') as f:
    f.writelines(new_lines)

print("Fixed!")