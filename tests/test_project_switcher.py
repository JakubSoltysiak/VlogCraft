from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import unittest

from desktop_projects import DesktopProjects
from project_history import ProjectHistory, project_key


class ProjectSwitcherTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.current=self.root/'current.vlogcraft'
        self.current.write_text('{"name":"acknowledged"}')
        self.choices=[]
        self.opened=[]
        def validate(value):
            if 'name' not in value:
                raise ValueError('Invalid project.')
            return value
        self.app=DesktopProjects(self.current,self.root/'preferences',
            lambda action,previous:self.choices.pop(0),self.opened.append,validate,
            lambda action:{'name':'draft','tracks':[1] if action=='save-as' else []})

    def test_explicit_open_and_recent_use_only_selected_files(self):
        p=self.root/'other.vlogcraft';p.write_text('{"name":"other"}')
        self.assertFalse(self.app.command({'action':'projects'})['entries'])
        self.choices.append(p)
        self.app.command({'action':'open'})
        key=project_key(p)
        self.app.command({'action':'pin','id':key})
        ticket=self.app.command({'action':'prepare-project','operation':'recent','id':key})
        self.app.command(dict(action='open-prepared',**ticket))
        self.assertEqual(self.opened,[p,p])
        self.assertTrue(self.app.history.list(self.current)['entries'][0]['pinned'])
        self.app.command({'action':'remove','id':key})
        self.assertTrue(p.exists())
        with self.assertRaises(ValueError):
            self.app.command({'action':'prepare-project','operation':'recent','id':key})

    def test_create_copy_cancel_locate_and_clear(self):
        self.choices.append(None)
        self.assertTrue(self.app.command({'action':'new'})['cancelled'])
        self.choices.append(self.root/'copy')
        self.app.command({'action':'save-as'})
        p=self.opened[-1]
        self.assertEqual(json.loads(p.read_bytes())['tracks'],[1])
        self.choices.append(p)
        with self.assertRaisesRegex(ValueError,'new filename'):
            self.app.command({'action':'new'})
        key=project_key(p);self.app.command({'action':'pin','id':key})
        moved=self.root/'moved.vlogcraft';p.rename(moved)
        self.assertTrue(self.app.history.list(self.current)['entries'][0]['missing'])
        self.choices.append(moved)
        ticket=self.app.command({'action':'prepare-project','operation':'locate','id':key})
        self.app.command(dict(action='open-prepared',**ticket))
        records=ProjectHistory(self.app.history.file.parent).list(self.current)['entries']
        self.assertEqual([(r['path'],r['pinned']) for r in records],[(str(moved),True)])
        self.app.command({'action':'clear'})
        self.assertTrue(moved.is_file())
        self.assertFalse(self.app.history.list(self.current)['entries'])

    def test_concurrent_windows_preserve_distinct_entries(self):
        paths=[self.root/f'{n}.vlogcraft' for n in range(8)]
        for p in paths:p.write_text('{}')
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(self.app.history.visit,paths))
        rows=self.app.history.list(self.current)['entries']
        self.assertEqual(len(rows),len(paths))
        self.assertEqual(sorted(r['lastOpened'] for r in rows),[r['lastOpened'] for r in rows][::-1])

    def test_prepare_never_creates_files_and_ticket_is_single_use(self):
        p=self.root/'next.vlogcraft';self.choices.append(p)
        ticket=self.app.command({'action':'prepare-project','operation':'new'})
        self.assertFalse(p.exists())
        self.app.command(dict(action='open-prepared',**ticket))
        with self.assertRaises(ValueError):
            self.app.command(dict(action='open-prepared',**ticket))
        self.assertEqual(self.opened,[p])
        self.assertEqual(self.current.read_text(),'{"name":"acknowledged"}')

