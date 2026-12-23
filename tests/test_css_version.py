"""Pages must link the stylesheet with a version, or the host's week long
cache keeps showing old styles after a deploy."""
import os
import tempfile
import unittest

from pipeline.cssversion import css_version, stamp, stamp_html


class CssVersionTest(unittest.TestCase):
    def test_every_link_form_gets_stamped(self):
        for href in ('../localspot.css', '../../localspot.css', '/localspot.css',
                     'localspot.css', 'https://localspothq.com/phoenixville/localspot.css'):
            out = stamp_html(f'<link rel="stylesheet" href="{href}">', 'abc123')
            self.assertIn(f'href="{href}?v=abc123"', out)

    def test_stamping_twice_does_not_stack(self):
        once = stamp_html('<link rel="stylesheet" href="../localspot.css">', 'aaa111')
        twice = stamp_html(once, 'bbb222')
        self.assertIn('href="../localspot.css?v=bbb222"', twice)
        self.assertNotIn('aaa111', twice)

    def test_other_stylesheets_untouched(self):
        html = '<link rel="stylesheet" href="app.css">'
        self.assertEqual(stamp_html(html, 'abc123'), html)

    def test_version_follows_the_styles(self):
        with tempfile.TemporaryDirectory() as d:
            css = os.path.join(d, 'localspot.css')
            with open(css, 'w') as f:
                f.write('a{}')
            v1 = css_version(css)
            with open(css, 'w') as f:
                f.write('b{}')
            self.assertNotEqual(v1, css_version(css))

    def test_stamp_walks_the_output(self):
        with tempfile.TemporaryDirectory() as d:
            css = os.path.join(d, 'localspot.css')
            with open(css, 'w') as f:
                f.write('a{}')
            os.makedirs(os.path.join(d, 'town', 'kids'))
            page = os.path.join(d, 'town', 'kids', 'index.html')
            with open(page, 'w', encoding='utf-8') as f:
                f.write('<link rel="stylesheet" href="../localspot.css">')
            n, v = stamp(d, css)
            self.assertEqual(n, 1)
            with open(page, encoding='utf-8') as f:
                self.assertIn(f'localspot.css?v={v}"', f.read())


if __name__ == '__main__':
    unittest.main()
