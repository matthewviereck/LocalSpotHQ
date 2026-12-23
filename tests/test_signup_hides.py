"""After a good sign-up the email box must leave the screen.

The form's class sets display:flex, which beats the plain `hidden`
attribute, so the box used to stay above the thank you line.
"""
from pathlib import Path

from pipeline.event_pages import SIGNUP_HTML

ROOT = Path(__file__).resolve().parent.parent


def test_script_hides_the_form_itself():
    assert 'f.style.display="none"' in SIGNUP_HTML


def test_stylesheet_lets_hidden_win():
    css = (ROOT / 'assets' / 'localspot.css').read_text(encoding='utf-8')
    assert '.signup[hidden] { display: none; }' in css
