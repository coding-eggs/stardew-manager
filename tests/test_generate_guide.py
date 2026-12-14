"""The CI catalog must work offline with only the checked-in data and template."""
import html
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[1] / 'scripts'), *sys.path]):
    import generate_guide as guide


class GuideTests(unittest.TestCase):
    def test_all_entries_links_and_deterministic_output(self):
        rows = json.loads((guide.RESOURCES / 'catalog.json').read_text(encoding='utf-8-sig'))
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'release' / 'index.html'
            guide.generate(target)
            raw = target.read_bytes()
            guide.generate(target)
            self.assertEqual(raw, target.read_bytes())
        page = raw.decode('utf-8')
        self.assertNotIn('{{', page)
        self.assertNotIn('archives/', page)
        self.assertEqual(page.count('<details class="item"'), len(rows))
        self.assertEqual(page.count('data-group="zh-CN" data-language='), sum(r['group'] == 'zh-CN' for r in rows))
        ids = re.findall(r'\bid="([^"]+)"', page)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertFalse(set(re.findall(r'href="#([^"]+)"', page)) - set(ids))
        urls = re.findall(r'class="src" href="([^"]+)"', page)
        self.assertCountEqual(map(html.unescape, urls), [r['url'] for r in rows if r.get('url')])
        self.assertCountEqual(re.findall(r'<code>([a-f0-9]{64})</code>', page), [r['sha256'] for r in rows])
        self.assertIn('汉化安装顺序', page)
        self.assertIn('优先使用 · ', page)

    def test_escape_metadata_and_reject_unsafe_urls(self):
        row = dict(modId=2400, fileId=42, name='<script>bad()</script>', source='nexus',
                   group='loader', version='1', bytes=100, sha256='f' * 64, components=[],
                   fileName='example.zip', requiresModIds=[], zhStatus='embedded',
                   url='https://www.nexusmods.com/stardewvalley/mods/2400?tab=files&file_id=42')
        with tempfile.TemporaryDirectory() as tmp, patch.object(guide, 'RESOURCES', Path(tmp)):
            catalog, target = Path(tmp) / 'catalog.json', Path(tmp) / 'index.html'
            (Path(tmp) / 'guide.txt').write_text('2400|加载器|A"B|说明|使用方法', encoding='utf-8')
            catalog.write_text(json.dumps([row]), encoding='utf-8')
            guide.generate(target)
            page = target.read_text(encoding='utf-8')
            self.assertIn('&lt;script&gt;bad()&lt;/script&gt;', page)
            self.assertIn('data-name="A&quot;B"', page)
            catalog.write_text(json.dumps([dict(row, url='javascript:bad()')]), encoding='utf-8')
            with self.assertRaises(ValueError):
                guide.generate(target)
