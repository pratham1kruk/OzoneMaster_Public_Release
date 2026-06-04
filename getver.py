import re, pathlib
t = pathlib.Path('src/version.py').read_text()
m = re.search(r'APP_VERSION\s*=\s*["\']([^"\']+)["\']', t)
print(m.group(1) if m else "")
