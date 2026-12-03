with open(r'c:\Users\user\Desktop\__1Final Project\core\structural_model.py', 'r') as f:
    content = f.read()

lines = content.split('\n')

# Print lines 107-130 for debugging
for i in range(106, min(130, len(lines))):
    print(f'{i+1}: {repr(lines[i])}')