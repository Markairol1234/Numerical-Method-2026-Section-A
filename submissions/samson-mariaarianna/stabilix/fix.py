line_list = []
with open(r'c:\Users\user\Desktop\_1Final Project\core\structural_model.py', 'r') as f:
    line_list = f.readlines()

# Fix line 110 (def set_coords) - add 8 spaces indentation
if len(line_list) > 109:
    line_list[109] = '        ' + line_list[109].lstrip()

# Fix line 117 (class Member:) - add 4 spaces indentation  
if len(line_list) > 116:
    line_list[116] = '    ' + line_list[116].lstrip()

# Fix lines 118-125 (Member attributes) - add 8 spaces indentation  
for i in range(117, min(125, len(line_list))):
    line_list[i] = '        ' + line_list[i].lstrip()

with open(r'c:\Users\user\Desktop\_1Final Project\core\structural_model.py', 'w') as f:
    f.writelines(line_list)

print("Done!")