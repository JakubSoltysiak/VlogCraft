"""Project commands for one desktop window. The host owns its project and jobs."""
import json
import os
from pathlib import Path
import secrets
from threading import Lock

import project_store
from project_history import ProjectHistory


class DesktopProjects:
    def __init__(self, current, folder, choose, launch, validate, document):
        self.current = current
        self.history = ProjectHistory(folder)
        self.choose = choose
        self.launch = launch
        self.validate = validate
        self.document = document
        self.lock = Lock()
        self.pending = None

    def prepare(self, action, key):
        if action not in ('new','open','save-as','recent','locate'):
            raise ValueError('Unknown project command.')
        if action in ('recent','locate'):
            known = self.history.entry(key)
            if action=='recent':
                if not known.is_file():
                    raise ValueError('Project is missing. Choose Locate to find its new location.')
                selected = known
            else:
                selected = self.choose('open', known)
        else:
            selected = self.choose(action, self.current)
        if not selected:
            return {'cancelled':True}
        path = Path(selected).resolve()
        if action in ('new','save-as') and path.suffix.lower()!='.vlogcraft':
            path = path.with_suffix('.vlogcraft')
        if path == self.current:
            return {'current':True}
        if action in ('new','save-as'):
            if path.exists():
                raise ValueError('Choose a new filename to keep both projects.')
        elif not path.is_file() or project_store.load(path, self.validate)[0] is None:
            raise ValueError('Choose an existing VlogCraft project.')
        token = secrets.token_hex(16)
        self.pending = (token,action,path,key)
        return {'ticket':token}

    def finish(self, ticket):
        if not self.pending or self.pending[0]!=ticket:
            raise ValueError('Choose the project again.')
        _,action,path,key = self.pending
        self.pending = None
        if action in ('new','save-as'):
            document = self.document(action)
            document['name'] = path.stem
            data = json.dumps(document, ensure_ascii=False, allow_nan=False).encode('utf8')
            with path.open('xb') as file:
                try:
                    file.write(data)
                    file.flush()
                    os.fsync(file.fileno())
                except BaseException:
                    file.close()
                    path.unlink(missing_ok=True)
                    raise
        elif not path.is_file() or project_store.load(path,self.validate)[0] is None:
            raise ValueError('The selected project is no longer available.')
        self.launch(path)
        self.history.visit(path, replacing=key if action=='locate' else None)
        return {'opened':str(path)}

    def command(self, data):
        action = data.get('action')
        with self.lock:
            if action=='projects':
                return self.history.list(self.current)
            if action in ('pin','unpin','remove','clear'):
                self.history.edit(action,data.get('id'))
                return self.history.list(self.current)
            if action=='prepare-project':
                self.pending = None
                return self.prepare(data.get('operation'), data.get('id'))
            if action=='open-prepared':
                return self.finish(data.get('ticket'))
            if action in ('new','open','save-as'):
                result = self.prepare(action,None)
                return self.finish(result['ticket']) if 'ticket' in result else result
            raise ValueError('Unknown project command.')

