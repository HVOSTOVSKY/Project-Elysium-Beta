"""Scope cancellation to the specific running IDE check."""
import threading
import time
import uuid


class CodeJobs:
    def __init__(self):
        self.lock, self.jobs = threading.Lock(), {}

    def start(self, action):
        key, stop = uuid.uuid4().hex, threading.Event()
        with self.lock:

            for old in [k for k, j in self.jobs.items() if j['state'] == 'done' and time.time() - j['ts'] > 3600]:
                self.jobs.pop(old)
            if sum(j['state'] == 'running' for j in self.jobs.values()) >= 2:
                raise ValueError('уже идут две проверки')
            self.jobs[key] = {'state': 'running', 'stop': stop, 'result': {}, 'ts': time.time()}

        def work():
            try:
                got = action(stop)
            except Exception as error:  # noqa: BLE001 - The client reports startup failures
                got = {'ok': False, 'status': 'unavailable', 'output': str(error)}
            with self.lock:
                if stop.is_set():
                    got = {**got, 'ok': False, 'status': 'cancelled'}
                self.jobs[key].update(state='done', result=got, ts=time.time())

        threading.Thread(target=work, daemon=True, name='ide-check').start()
        return {'id': key, 'state': 'running'}

    def get(self, key):
        with self.lock:
            job = self.jobs.get(key)
            return {'id': key, 'state': job['state'], 'result': dict(job['result'])} if job else {'state': 'missing'}

    def cancel(self, key):
        with self.lock:
            job = self.jobs.get(key)
            if job is None or job['state'] != 'running':
                return {'ok': False}
            job['stop'].set()
            return {'ok': True}

JOBS = CodeJobs()
