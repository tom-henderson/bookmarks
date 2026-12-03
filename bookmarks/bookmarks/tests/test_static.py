"""
Checks that the static files the templates load exist.

django-npm copies files from node_modules into static files using
NPM_FILE_PATTERNS, and collectstatic doesn't fail when a pattern matches
nothing. A JavaScript package update that moves or drops a file therefore
only shows up at runtime: a 404, or a 500 on every page that references it
with the manifest static files storage used in production.

The npm checks need node_modules (`npm ci`). Without it they're skipped,
unless REQUIRE_NODE_MODULES is set, as it is in the Docker `test` stage that
CI runs, so a missing node_modules fails CI instead of passing silently.
"""
import os
import re
from fnmatch import fnmatch
from unittest import skipIf

from django.conf import settings
from django.contrib.staticfiles import finders
from django.test import SimpleTestCase

NODE_MODULES = os.path.join(settings.NPM_ROOT_PATH, 'node_modules')
NODE_MODULES_REQUIRED = bool(os.environ.get('REQUIRE_NODE_MODULES'))
SKIP_REASON = 'node_modules not installed (run npm ci, or set REQUIRE_NODE_MODULES to fail instead)'
STATIC_TAG = re.compile(r"""{%\s*static\s+['"]([^'"]+)['"]""")


def template_static_paths():
    """Map each literal {% static '...' %} path to the templates that use it."""
    paths = {}
    for root, dirs, files in os.walk(settings.DJANGO_ROOT):
        dirs[:] = [d for d in dirs if d not in ('node_modules', 'static', 'media', '__pycache__')]
        if 'templates' not in root.split(os.sep):
            continue
        for name in files:
            if not name.endswith('.html'):
                continue
            path = os.path.join(root, name)
            with open(path, encoding='utf-8') as f:
                for static_path in STATIC_TAG.findall(f.read()):
                    paths.setdefault(static_path, []).append(os.path.relpath(path, settings.DJANGO_ROOT))
    return paths


class NodeModulesTests(SimpleTestCase):

    def test_node_modules_installed(self):
        if not NODE_MODULES_REQUIRED and not os.path.isdir(NODE_MODULES):
            self.skipTest(SKIP_REASON)
        self.assertTrue(os.path.isdir(NODE_MODULES), f'{NODE_MODULES} not found')


@skipIf(not NODE_MODULES_REQUIRED and not os.path.isdir(NODE_MODULES), SKIP_REASON)
class StaticFileTests(SimpleTestCase):

    def test_npm_file_patterns_match_files(self):
        """Every NPM_FILE_PATTERNS entry matches at least one file in its package."""
        missing = []
        for package, patterns in settings.NPM_FILE_PATTERNS.items():
            package_dir = os.path.join(NODE_MODULES, package)
            files = [
                os.path.relpath(os.path.join(root, name), NODE_MODULES)
                for root, _, names in os.walk(package_dir)
                for name in names
            ]
            for pattern in patterns:
                full_pattern = os.path.join(package, pattern)
                if not any(fnmatch(f, full_pattern) for f in files):
                    missing.append(full_pattern)
        self.assertEqual(missing, [], 'NPM_FILE_PATTERNS entries that match no files in node_modules')

    def test_template_static_references_exist(self):
        """Every {% static '...' %} path used in a template can be found."""
        paths = template_static_paths()
        self.assertTrue(paths, 'no {% static %} references found in templates')
        missing = {path: templates for path, templates in paths.items() if not finders.find(path)}
        self.assertEqual(missing, {}, 'static files referenced by templates but not found')
