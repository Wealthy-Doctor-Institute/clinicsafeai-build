"""The privacy engine while its models are still being checked and loaded (R1.2, NFR-002, D-58).

Checking and loading the models takes seconds to a minute. The PIN screen does not need them, so the
window shows it at once and the engine gets ready behind it. Nothing is ever checked by less than the
whole engine: a file added early waits until every model is verified and loaded, the service says
`degraded` until then (`/health`), and if a model cannot be verified no file is checked at all.
"""

from __future__ import annotations

import threading
from collections.abc import Callable

from deid.wordlists import usable_word_lists


class EngineNotReady(RuntimeError):
    """The engine did not load. Holds no detail of a file; the reason is `LateEngine.failure`."""


class LateEngine:
    """Stands where the privacy engine will be. Any use of it waits for the real one."""

    def __init__(self, load: Callable[[], object], start: bool = True, unload: Callable[[], None] = lambda: None) -> None:
        """
        Args:
            load (Callable): Verifies the models, loads them and returns the engine. Runs once for each
                `start()`, on a thread of its own.
            start (bool): Load now. An app joined to a clinic's server checks nothing itself and calls
                `start()` only when it comes back to this computer (D-62).
            unload (Callable): Lets go of what `load` keeps in this process besides the engine.
        """
        self.failure: Exception | None = None
        self._engine = None
        self._done = threading.Event()
        self._load, self._unload = load, unload
        self._state, self._loading = threading.Lock(), threading.Lock()       # the second one: one load at a time
        self.started = False
        if start:
            self.start()

    def start(self) -> None:
        """Loads the models, unless that was begun before."""
        with self._state:
            if self.started:
                return
            self.started = True
            threading.Thread(target=self._work, args=(self._done,), name="clinicsafeai-models", daemon=True).start()

    def stop(self) -> None:
        """Lets go of the models, also of those on their way: about 3 GB that an app joined to a clinic's server does not
        need (D-62). `start()` loads them again."""
        with self._state:
            if not self.started:
                return
            self.started, self._engine, self.failure, self._done = False, None, None, threading.Event()
        threading.Thread(target=self._let_go, name="clinicsafeai-models", daemon=True).start()

    def _let_go(self) -> None:
        with self._loading:                      # after a load that was on its way
            if not self.started:
                self._unload()

    def _work(self, done: threading.Event) -> None:
        with self._loading:
            if done is not self._done:           # stopped before it began
                return
            engine = failure = None
            try:
                engine = self._load()
            except Exception as exc:             # kept for whoever waits: no file is checked without an engine
                failure = exc
            with self._state:
                if done is self._done:           # else stopped meanwhile: nobody wants this one any more
                    self._engine, self.failure = engine, failure
                    done.set()
            engine = None

    @property
    def ready(self) -> bool:
        return self._done.is_set() and self.failure is None

    @property
    def loading(self) -> bool:
        return not self._done.is_set()

    def wait(self, stop: Callable[[], bool] = lambda: False) -> object | None:
        """
        Waits for the engine.

        Args:
            stop (Callable): Asked a few times a second; True gives up waiting.

        Returns:
            object | None: The engine, or None when `stop` ended the wait.

        Raises:
            EngineNotReady: It could not be loaded.
        """
        while not self._done.wait(0.2):
            if stop():
                return None
        if self.failure is not None:
            raise EngineNotReady("the engine could not be loaded") from None
        return self._engine

    # The calls that come before any file: Settings saves the lists, locking clears them and forgets the open files.
    def set_word_lists(self, always, never, asked=()) -> None:
        """Until the models are loaded the lists are only checked: the first file loads them from the vault, so
        none is in memory behind the PIN screen (SEC-6). Raises ValueError for an entry that cannot be used."""
        if self.ready:
            self._engine.set_word_lists(always, never, asked=asked)
        else:
            usable_word_lists(always, never, asked)

    def forget(self, job_id: str) -> None:
        if self.ready:
            self._engine.forget(job_id)

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self.wait(), name)
