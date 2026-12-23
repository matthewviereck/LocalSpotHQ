"""Stamp every built page's link to localspot.css with a version.

The host's cache keeps localspot.css for a week under its plain address, so a
style change did not reach visitors after a deploy (the wider page column on
2026-12-23 was live in the file but not on screen). The stamp is a short hash
of the stylesheet, so the address changes only when the styles do.

Run after every area and the hub are built:
    python pipeline/cssversion.py
"""
import hashlib
import os
import re
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DESIGN_CSS = os.path.join(PROJECT_ROOT, 'assets', 'localspot.css')

_LINK = re.compile(r'(href="[^"]*localspot\.css)(?:\?v=[0-9a-f]+)?"')


def css_version(css_path=DESIGN_CSS):
    with open(css_path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()[:10]


def stamp_html(html, version):
    return _LINK.sub(lambda m: f'{m.group(1)}?v={version}"', html)


def stamp(output_root, css_path=DESIGN_CSS):
    """Rewrite every .html under output_root. Returns how many files changed."""
    version = css_version(css_path)
    changed = 0
    for folder, _dirs, files in os.walk(output_root):
        for name in files:
            if not name.endswith('.html'):
                continue
            path = os.path.join(folder, name)
            with open(path, encoding='utf-8') as f:
                html = f.read()
            new = stamp_html(html, version)
            if new != html:
                with open(path, 'w', encoding='utf-8', newline='') as f:
                    f.write(new)
                changed += 1
    return changed, version


if __name__ == '__main__':
    root = sys.argv[1] if len(sys.argv) > 1 else os.path.join(PROJECT_ROOT, 'output')
    n, v = stamp(root)
    print(f">> Stylesheet links stamped ?v={v} in {n} pages")
