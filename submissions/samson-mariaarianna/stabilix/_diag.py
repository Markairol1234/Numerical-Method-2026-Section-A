import os, subprocess, sys

root = 'c:/Users/user/Desktop/__1Final Project'
errors = []
count = 0
for dirpath, dirnames, filenames in os.walk(root):
    if '_backups' in dirpath or '__pycache__' in dirpath:
        continue
    for fn in filenames:
        if fn.endswith('.py'):
            count += 1
            fp = os.path.join(dirpath, fn)
            r = subprocess.run([sys.executable, '-m', 'py_compile', fp], capture_output=True, text=True)
            if r.returncode != 0:
                errors.append(f'{fp}: {r.stderr.strip()}')

with open('c:/Users/user/Desktop/__1Final Project/compile_errors.txt', 'w') as f:
    f.write(f'Checked {count} files. Compilation errors: {len(errors)}\n')
    for e in errors:
        f.write(e + '\n')

print(f'Done. {len(errors)} compilation errors found.')
for e in errors:
    print(e)