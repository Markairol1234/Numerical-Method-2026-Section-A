import os, subprocess, sys

tests_dir = 'c:/Users/user/Desktop/__1Final Project/tests'
results = []
for fn in sorted(os.listdir(tests_dir)):
    if fn.startswith('test_') and fn.endswith('.py') and fn != '__init__.py':
        modname = fn[:-3]
        r = subprocess.run([sys.executable, '-m', 'unittest', f'tests.{modname}', '-v'], 
                         capture_output=True, text=True, cwd='c:/Users/user/Desktop/__1Final Project')
        output = r.stdout + r.stderr
        # Count passes and failures
        passes = output.count('... ok')
        fails = output.count('FAIL') + output.count('ERROR')
        errors_in_output = [line.strip() for line in output.split('\n') if 'ERROR' in line or 'FAIL' in line]
        results.append((modname, r.returncode, passes, fails, errors_in_output[:5]))

with open('c:/Users/user/Desktop/__1Final Project/test_results_summary.txt', 'w') as f:
    total_pass = 0
    total_fail = 0
    for modname, rc, passes, fails, errs in results:
        total_pass += passes
        total_fail += fails
        f.write(f'{modname}: rc={rc} passes={passes} fails={fails}\n')
        for e in errs:
            f.write(f'  {e}\n')
    f.write(f'\nTOTAL: passes={total_pass} fails={total_fail}\n')

print(f'TOTAL: passes={total_pass} fails={total_fail}')
for modname, rc, passes, fails, errs in results:
    if fails > 0:
        print(f'{modname}: {passes} passes, {fails} fails')
        for e in errs:
            print(f'  {e}')