"""Reuse isolated SDKs during a list request while retaining a timeout per call."""

import contextlib
from contextvars import ContextVar
import json
import logging
import os
from queue import Empty, Queue
import subprocess
import sys
from threading import Thread
from time import perf_counter


logger = logging.getLogger(__name__)
_workers = ContextVar('market_workers', default=None)
# TqSdk retains subscribed series until its connection closes.
_MAX_CALLS_PER_WORKER = 16


class _Worker:
    def __init__(self, command, cwd):
        self.process = subprocess.Popen(
            [*command, '--session'], cwd=cwd, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            encoding='utf-8', env={**os.environ, 'PYTHONIOENCODING': 'utf-8'},
        )
        self.calls = 0
        self.responses = Queue()
        self.reader = Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self):
        try:
            for line in self.process.stdout:
                self.responses.put(line)
        except (OSError, UnicodeError):
            pass
        finally:
            self.responses.put(None)

    def request(self, payload, timeout):
        self.calls += 1
        self.process.stdin.write(json.dumps(payload) + '\n')
        self.process.stdin.flush()
        try:
            response = self.responses.get(timeout=timeout)
        except Empty:
            raise subprocess.TimeoutExpired(self.process.args[0], timeout) from None
        if response is None:
            raise EOFError('Market worker exited before returning a response')
        envelope = json.loads(response)
        if not isinstance(envelope, dict) or not isinstance(envelope.get('result'), dict):
            raise ValueError('Invalid market worker response')
        return envelope

    def close(self, *, force=False):
        try:
            if force:
                self._kill()
            try:
                self.process.stdin.close()
            except OSError:
                pass
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self._kill()
                self.process.wait()
        finally:
            self.reader.join()
            self.process.stdout.close()

    def _kill(self):
        try:
            self.process.kill()
        except ProcessLookupError:
            pass


@contextlib.contextmanager
def market_worker_session():
    workers = {}
    context = _workers.set(workers)
    try:
        yield
    finally:
        _workers.reset(context)
        for worker in workers.values():
            worker.close()


def request_scoped_worker(provider, command, request, *, timeout, cwd=None):
    workers = _workers.get()
    if workers is None:
        return None

    started = perf_counter()
    worker = workers.get(provider)
    if worker is not None and worker.calls >= _MAX_CALLS_PER_WORKER:
        workers.pop(provider).close()
        worker = None
    reused = worker is not None
    if worker is None:
        worker = workers[provider] = _Worker(command, cwd)
    try:
        response = worker.request(request, timeout)
    except (OSError, EOFError, ValueError, subprocess.TimeoutExpired):
        workers.pop(provider)
        worker.close(force=True)
        logger.debug('Market worker %s failed after %.0f ms (process_reused=%s)',
                     provider, (perf_counter() - started) * 1000, reused)
        raise
    result = response['result']
    if result.get('restart_worker'):
        workers.pop(provider).close()
    logger.debug('Market worker %s total_ms=%.0f process_reused=%s sdk_setup_ms=%s fetch_ms=%s outcome=%s',
                 provider, (perf_counter() - started) * 1000, reused, response.get('sdk_setup_ms'),
                 response.get('fetch_ms'), 'error' if 'error' in result else 'ok')
    return result


def serve_worker(open_session, collect, error_response, close_session=None):
    """Run the line protocol inside the child with SDK output kept off stdout."""
    session = None
    output = sys.stdout
    with open(os.devnull, 'w', encoding='utf-8') as quiet, \
            contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(quiet):
        try:
            for line in sys.stdin:
                request = json.loads(line)
                start = ready = perf_counter()
                setup_ms = 0
                try:
                    if session is None:
                        session = open_session(request)
                        ready = perf_counter()
                        setup_ms = round((ready - start) * 1000)
                    result = collect(session, request)
                except Exception as error:
                    result = error_response(error, request)
                    if session is None:
                        ready = perf_counter()
                        setup_ms = round((ready - start) * 1000)
                response = {'result': result, 'sdk_setup_ms': setup_ms,
                            'fetch_ms': round((perf_counter() - ready) * 1000)}
                try:
                    encoded = json.dumps(response, ensure_ascii=False, allow_nan=False)
                except (TypeError, ValueError) as error:
                    response['result'] = error_response(error, request)
                    encoded = json.dumps(response, ensure_ascii=False, allow_nan=False)
                print(encoded, file=output, flush=True)
                if response['result'].get('restart_worker'):
                    return
        finally:
            if close_session is not None and session is not None:
                close_session(session)
