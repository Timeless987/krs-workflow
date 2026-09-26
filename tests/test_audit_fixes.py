"""Regression cases from audit AUD-I-001 through AUD-I-004."""
import json
import io
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from krs_workflow.engine import Engine
from krs_workflow.exporter import export_run
from krs_workflow.importer import create_run, import_into
from krs_workflow.models import RunConfig
from krs_workflow.operations import reparse
from krs_workflow.resources import NoResourceGuard, ResourcePause, ResourceUnavailable
from krs_workflow.smoke import SimClock, SimTransport, fixture
from krs_workflow.storage import Store
from krs_workflow.transport import Response


class Crash(BaseException): pass


class AuditRegressionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.stores = []
        self.import_guard = patch('krs_workflow.importer.ResourceGuard', lambda *a, **kw: NoResourceGuard())
        self.import_guard.start()

    def tearDown(self):
        for s in self.stores:
            try: s.close()
            except Exception: pass
        self.import_guard.stop()
        self.tmp.cleanup()

    def new(self, name, text='KRS\n1\n'):
        source = self.root / (name + '.csv')
        source.write_text(text, encoding='utf-8')
        s = create_run(source, self.root / name, RunConfig(max_run_disk_mib=256, min_free_disk_mib=0))
        self.stores.append(s)
        return s

    def run_engine(self, s, handler=None, budget=20):
        clock = SimClock()
        return Engine(s, SimTransport(handler, clock), clock, NoResourceGuard()).run(budget, wait=True)

    def export(self, s, **kwargs):
        return export_run(s, guard=NoResourceGuard(), **kwargs)

    def test_AUD_I_001_incomplete_reimport_cannot_export(self):
        for name, value in [('invalid', 'bad'), ('valid', '1')]:
            with self.subTest(name=name):
                s = self.new(name, f'KRS\n{value}\n')
                import_into(s, column='Missing')
                before = s.get('reason')
                self.assertFalse(s.get('import_complete'))
                with self.assertRaises(ValueError): self.export(s)
                self.assertEqual(s.get('status'), 'NEEDS_INPUT')
                self.assertEqual(s.get('reason'), before)
                self.assertFalse((s.root / 'exports').exists())
                import_into(s, column='KRS')
                self.run_engine(s)
                self.export(s)
                self.assertEqual(s.get('status'), 'COMPLETED' if name == 'valid' else 'COMPLETED_WITH_EXCEPTIONS')

    def test_AUD_I_002_unknown_periods_remain_separate(self):
        for name, period in [('empty', ''), ('ambiguous', 'okres nieczytelny')]:
            with self.subTest(name=name):
                s = self.new(name)
                self.run_engine(s, lambda k,t,n: Response(200, json.dumps(fixture(k,t,(period,period))).encode()))
                target = self.export(s)
                mentions = json.loads((target / 'opinie_okresy.json').read_text())
                self.assertEqual(len(mentions), 4)
                self.assertEqual(sum(len(m['dowody']) for m in mentions), 4)
                self.assertTrue(all(m['rok'] is None for m in mentions))
                self.assertEqual(s.get('status'), 'COMPLETED_WITH_EXCEPTIONS')

    def test_AUD_I_003_partial_export_restart(self):
        s = self.new('restart')
        self.run_engine(s, budget=1)
        with self.assertRaises(Crash):
            self.export(s, crash_hook=lambda stage: (_ for _ in ()).throw(Crash()))
        path = s.root
        s.close()
        s = Store(path); self.stores.append(s)
        target = self.export(s)
        summary = json.loads((target / 'podsumowanie.json').read_text())
        self.assertEqual(s.get('status'), 'PAUSED')
        self.assertEqual(summary['status'], 'PAUSED')
        self.assertEqual(s.pending(), 1)
        self.assertEqual(len(json.loads((target / 'firmy_z_opinia.json').read_text())), 1)
        self.assertEqual(list((s.root / 'exports').glob('.partial-*')), [])
        self.assertEqual(self.export(s), target)
        self.run_engine(s)
        final = self.export(s)
        self.assertEqual(s.get('status'), 'COMPLETED')
        self.assertTrue(target.exists())
        self.assertNotEqual(target, final)

    def test_AUD_I_004_reparse_checks_destination_before_copy(self):
        s = self.new('source'); self.run_engine(s)
        target = self.root / 'no-space'
        with patch('krs_workflow.resources.psutil.Process') as process, \
             patch('krs_workflow.resources.psutil.virtual_memory', return_value=SimpleNamespace(available=2**32)), \
             patch('shutil.disk_usage', return_value=SimpleNamespace(free=0)) as disk:
            process.return_value.memory_info.return_value.rss = 1024
            process.return_value.children.return_value = []
            with self.assertRaises(ResourcePause): reparse(s.root, target)
            self.assertGreater(disk.call_count, 0)
        self.assertFalse(target.exists())
        self.assertEqual(list(self.root.glob('.reparse-*')), [])
        self.assertEqual(s.pending(), 0)

    def test_AUD_I_004_missing_metrics_is_explicit(self):
        s = self.new('metrics'); self.run_engine(s)
        with patch('shutil.disk_usage', side_effect=OSError('metrics unavailable')):
            with self.assertRaises(ResourceUnavailable): reparse(s.root, self.root / 'new')
        self.assertFalse((self.root / 'new').exists())

    def test_AUD_I_004_limits_during_copy_and_parse_preserve_source(self):
        from krs_workflow.parser import parse_source as real_parse
        s = self.new('protected'); self.run_engine(s)
        original = s.db.execute('SELECT assessment FROM companies').fetchone()[0]
        for phase in ['copy', 'parse']:
            with self.subTest(phase=phase):
                parsed = []
                class Guard(NoResourceGuard):
                    def account(self, size):
                        if phase == 'copy': raise ResourcePause('RUN_DISK_BUDGET')
                    def check(self, reserve=0):
                        if phase == 'parse' and parsed: raise ResourcePause('RSS_LIMIT')
                def parse(*args):
                    result = real_parse(*args); parsed.append(True); return result
                target = self.root / ('limited-' + phase)
                with patch('krs_workflow.operations.parse_source', side_effect=parse):
                    with self.assertRaises(ResourcePause): reparse(s.root, target, guard_factory=lambda *args: Guard())
                self.assertFalse(target.exists())
                self.assertEqual(list(self.root.glob('.reparse-*')), [])
                self.assertEqual(s.db.execute('SELECT assessment FROM companies').fetchone()[0], original)
        target = self.root / 'successful'
        newer = reparse(s.root, target, guard_factory=lambda *args: NoResourceGuard())
        self.stores.append(newer)
        self.assertEqual(newer.get('status'), 'READY')
        self.assertNotEqual(newer.get('run_id'), s.get('run_id'))
        self.assertEqual(newer.db.execute('SELECT assessment FROM companies').fetchone()[0], original)

    def test_AUD_I_003_access_pause_survives_export_restart(self):
        s = self.new('access')
        self.run_engine(s, lambda *args: Response(403, b'denied'))
        reason = s.get('reason')
        with self.assertRaises(Crash):
            self.export(s, crash_hook=lambda stage: (_ for _ in ()).throw(Crash()))
        target = self.export(s)
        self.assertEqual(s.get('status'), 'NEEDS_INPUT')
        self.assertEqual(s.get('reason'), reason)
        self.assertEqual(json.loads((target/'podsumowanie.json').read_text())['status'], 'NEEDS_INPUT')

    def test_windows_redirected_console_handles_polish_paths(self):
        from krs_workflow.cli import main
        raw = io.BytesIO()
        err = io.BytesIO()
        output = io.TextIOWrapper(raw, encoding='cp1252')
        errors = io.TextIOWrapper(err, encoding='cp1252')
        try:
            with patch('sys.stdout', output), patch('sys.stderr', errors), \
                 patch('krs_workflow.smoke.smoke_test', return_value={'path':'przebieg Łódź','status':'PASS'}):
                self.assertEqual(main(['smoke', 'unused']), 0)
                output.flush()
                self.assertEqual(json.loads(raw.getvalue().decode('utf-8'))['path'], 'przebieg Łódź')
        finally:
            output.close(); errors.close()


if __name__ == '__main__': unittest.main()
