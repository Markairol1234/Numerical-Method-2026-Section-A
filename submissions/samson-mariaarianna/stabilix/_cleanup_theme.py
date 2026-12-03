content = open('c:\\Users\\user\\Desktop\\__FINAL PROJECT\\bridge_ui_theme.py', 'r').read()
lines = content.split('\n')
# Find line index of set_theme
set_theme_idx = None
for i, line in enumerate(lines):
    if line.startswith('def set_theme('):
        set_theme_idx = i
        break
if set_theme_idx:
    # Keep lines 0-69 (through STYLE = ""), then blank line, then set_theme onwards
    new_lines = lines[:70] + [''] + lines[set_theme_idx:]
    new_content = '\n'.join(new_lines)
    open('c:\\Users\\user\\Desktop\\__FINAL PROJECT\\bridge_ui_theme.py', 'w').write(new_content)
    print('File cleaned up successfully')
    print(f'Original lines: {len(lines)}, New lines: {len(new_lines)}')
else:
    print('Could not find set_theme')
