"""
Whether the sign-up page reads in Spanish.

`/accounts/signup/` creates no account any more. What it does instead is
explain that an Ibercivis account is how a new one is made, that an Ibercivis
account starts empty, and that one at an address already used here will not
sign you in. Explaining that is the page's only job, so a visitor who reads
Spanish and finds the page in English has been told nothing at all.

The strings come out of the template through the same extractor `makemessages`
uses, so one added to the page and never translated fails here rather than
reaching that visitor. Django reads a compiled catalogue and `locale/` holds
only the `.po` source, so a copy is compiled into a temporary directory and
Django is asked for each string there -- the working tree is left alone, and a
`.po` msgfmt rejects fails the same way an untranslated string does.

Two things this deliberately leaves alone. The sign-in page beside it is the
application's own template, which this branch barely touches and whose strings
the catalogue already carries, so holding it to this would mean failing
somebody else's edits here. And whether the running site compiles the catalogue
at all is `Dockerfile.local` locally and the deployment elsewhere: no case can
see either, which is why the one below compiles a copy of its own. Where there
is no `msgfmt` to compile with it says so and skips, and inside the container
there always is.
"""

import ast
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import settings
from django.test import SimpleTestCase, override_settings
from django.utils import translation
from django.utils.translation import gettext
from django.utils.translation.template import templatize

PAGE = Path(settings.BASE_DIR) / "templates" / "account" / "signup_closed.html"
SPANISH = Path(settings.BASE_DIR) / "locale" / "es" / "LC_MESSAGES" / "django.po"

# What `templatize` leaves behind for xgettext to read: one call per marked
# string, the string itself a Python literal. Both quotes have to be accepted,
# because `templatize` writes that literal with `%r`, which reaches for double
# quotes around a string holding an apostrophe.
MARKED = re.compile(r"""gettext\(u('(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")\)""")


def marked_strings(template):
    """Every string the template marks for translation, as gettext sees it."""
    extracted = templatize(template.read_text(encoding="utf-8"), origin=str(template))
    return sorted({ast.literal_eval(literal) for literal in MARKED.findall(extracted)})


def compile_spanish_into(directory):
    """Compile the Spanish catalogue under `directory`, in the layout Django reads.

    The flags are `compilemessages`' own, `--check-format` included, so a
    translation whose placeholders do not match its original is refused here as
    it would be where the site is served.
    """
    messages = Path(directory) / "es" / "LC_MESSAGES"
    messages.mkdir(parents=True)
    shutil.copy(SPANISH, messages / "django.po")
    subprocess.run(
        ["msgfmt", "--check-format",
         "--output-file", str(messages / "django.mo"), str(messages / "django.po")],
        check=True,
    )


class TheSignUpPageInSpanish(SimpleTestCase):
    """What a visitor asking for Spanish is shown."""

    def test_every_string_the_page_marks_has_a_spanish_translation(self):
        """A string left in English is one the catalogue hands back unchanged."""
        if shutil.which("msgfmt") is None:
            self.skipTest("no msgfmt here, so no catalogue can be compiled")
        marked = marked_strings(PAGE)
        # Extracting nothing would satisfy the assertion below while proving
        # nothing, and an extractor that stops matching is how that happens.
        self.assertNotEqual(marked, [])
        with TemporaryDirectory() as directory:
            compile_spanish_into(directory)
            with override_settings(LOCALE_PATHS=[directory]):
                with translation.override("es"):
                    in_english = [s for s in marked if gettext(s) == s]
        self.assertEqual(in_english, [])
