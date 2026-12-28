"""Independent observations of disposable protocol and storage components.

These stand-ins exercise the measurement boundary. They do not run a product or
write acceptance receipts. Only the observer owns target state and event order.
"""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, TimeoutError

LAB = Path(tempfile.gettempdir())/'supervisor-qa-lab'


def dispatch_fixture(fault):
    """The only way to affect a target is a request on this pipe."""
    def emit(kind, generation, value):
        print(json.dumps([kind, 'editor', 3, generation, value]), flush=True)
    emit('write', 1, 'Draft')
    emit('stopped', 1, None)
    if fault:
        emit('write', 1, 'Transient')
        emit('write', 1, 'Draft')
    emit('write', 2, 'Final')


def observe(fault):
    controls = dict(editor='Blank', unrelated='Other')
    events = []
    with subprocess.Popen([sys.executable,'-I','-B',__file__,'child',str(int(fault))],
                          stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,text=True) as child:
        try:
            for line in child.stdout:
                kind, target, consent, generation, value = json.loads(line)
                events.append(dict(seq=len(events),ns=time.monotonic_ns(),kind=kind,target=target,
                                   consent=consent,generation=generation,value=value))
                if kind=='write':
                    controls[target]=value
            complete=child.wait(timeout=3)==0
        finally:
            if child.poll() is None:
                child.kill()
    return dict(complete=complete,events=events,before='Blank',after=controls['editor'],other=controls['unrelated'])


def valid(trace):
    events=trace['events']
    return (trace['complete'] and trace['before']=='Blank' and trace['after']=='Final' and trace['other']=='Other'
            and all(e['seq']==i and e['target']=='editor' and e['consent']==3 and
                    (not i or e['ns']>=events[i-1]['ns']) for i,e in enumerate(events))
            and [(e['kind'],e['generation'],e['value']) for e in events]==[
                ('write',1,'Draft'),('stopped',1,None),('write',2,'Final')])


class History:
    def __init__(self,path):
        self.db=sqlite3.connect(path)
        self.db.executescript("CREATE TABLE activity(kind TEXT); CREATE TABLE tasks(name TEXT); INSERT INTO tasks VALUES('retained')")
    def add(self,kind,argument):
        with self.db:
            self.db.execute('INSERT INTO activity VALUES(?)',(kind,))
            self.db.execute('DELETE FROM activity WHERE rowid <= (SELECT MAX(rowid)-256 FROM activity)')
    def clear(self):
        with self.db:
            self.db.execute('DELETE FROM activity')


def components(folder):
    def provider(mode,request):
        if mode=='offline':
            raise ConnectionError('Provider unavailable')
        if mode=='invalid':
            raise ValueError('Invalid configuration')
        if mode=='slow':
            time.sleep(.15)
        return request.upper()
    statuses=[]
    with ThreadPoolExecutor(2) as worker:
        for mode,expected in [('offline',ConnectionError),('invalid',ValueError),('slow',TimeoutError)]:
            try:
                worker.submit(provider,mode,'request').result(.05)
            except expected:
                statuses.append(expected.__name__)
            else:
                raise AssertionError(mode)
            value=uuid.uuid4().hex
            assert worker.submit(provider,'ready',value).result(1)==value.upper()
    path=folder/'storage.db'
    history=History(path)
    db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
    def read():
        return [r[0] for r in db.execute('SELECT kind FROM activity ORDER BY rowid')]
    try:
        for i in range(260):
            history.add(str(i),'secret')
        assert read()==list(map(str,range(4,260)))
        history.clear()
        assert not read() and db.execute('SELECT name FROM tasks').fetchall()==[('retained',)]
        history.add('next','secret')
        assert read()==['next']
        return dict(failures=statuses,recovered=3,retention=256,clear=True,unrelated_preserved=True)
    finally:
        history.db.close()
        db.close()


if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='child':
        dispatch_fixture(bool(int(sys.argv[2])))
    else:
        LAB.mkdir(exist_ok=True)
        folder=Path(tempfile.mkdtemp(dir=LAB,prefix='observers'))
        clean,transient=observe(False),observe(True)
        assert valid(clean) and not valid(transient) and not valid(dict(clean,complete=False))
        # Challenge the production oracle admission filter separately. This checks
        # the protected strategy, never manufactures a native execution receipt.
        root=Path(__file__).resolve().parents[1]
        sys.path[:0]=[str(root),str(root/'supervisor')]
        from supervisor.functional_qa import _behavior_selection
        plan=dict(independent_trace=True,requires_change=True,literals=[])
        for enabled,trace,allowed in [(True,clean,True),(True,dict(clean,complete=False),False),
                                      (False,clean,False),(True,dict(clean,events=[]),False)]:
            scenario=dict(method='native',criterion_keys=[dict(criterion_id='fixture',target_key='trial')],
                          independent_probe=enabled,assertions=[dict(operator='equal',expected=json.dumps(trace))])
            try:
                _behavior_selection(plan,scenario,True)
            except ValueError:
                assert not allowed
            else:
                assert allowed
        report=dict(clean=clean,transient=transient,components=components(folder),scope='synthetic only')
        (folder/'observations.json').write_text(json.dumps(report,indent=2))
        print(folder,report['components'])
