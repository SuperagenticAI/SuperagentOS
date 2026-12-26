# SPDX-License-Identifier: Apache-2.0
"""Live feedback for the interactive setup wizard only."""
import os
import shutil
import threading
import time


def duration(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes}:{seconds:02d}"


class Progress:
    """Keep elapsed time visible even while curl, pip, git or disk writes block."""

    def __init__(self):
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.worker = threading.Thread(target=self._watch, daemon=True)
        self.plain = os.getenv("TERM", "dumb") == "dumb"
        self.label = None
        self.width = 0

    def __enter__(self):
        self.started = time.monotonic()
        self.worker.start()
        return self

    def __exit__(self, kind, error, traceback):
        self.stop.set()
        self.worker.join()
        self._finish()

    def _watch(self):
        while not self.stop.wait(5 if self.plain else 0.5):
            with self.lock:
                if self.label:
                    self._render()

    def line(self, text):
        with self.lock:
            self._finish()
            print(f"  {text}", flush=True)

    def stage(self, label, total=0, archives=0, *, wheels=None):
        with self.lock:
            self._finish()
            self.label, self.total, self.archives = label, total, archives
            self.wheels = wheels
            self.since = self.changed = time.monotonic()
            self.done = self.index = self.last = 0
            self.path = None
            self._render()

    def downloading(self, path):
        with self.lock:
            self.index += 1
            self.path = path

    def advance(self, amount=1):
        with self.lock:
            self.done += amount
            self.path = None

    def _render(self):
        now = time.monotonic()
        elapsed = now - self.since
        done = self.done
        if self.path is not None:
            # Observe the in-flight file without parsing subprocess output.
            try:
                done += self.path.stat().st_size
            except OSError:
                pass  # curl may still be connecting or retrying.
        if self.last != done:
            self.last, self.changed = done, now
        text = f"    {self.label}  {duration(elapsed)}"
        if self.wheels is not None:
            # A fresh venv starts empty. Count distribution records without
            # scraping pip output or promising an ETA for compilation.
            count = sum(1 for _ in self.wheels.glob("*.dist-info/RECORD"))
            text += f"  {count}/{self.total}"
        elif self.total:
            # Only report completion once the last archive passed its digest check.
            pct = min(99 if self.path is not None else 100, done * 100 // self.total)
            text += f"  {pct:3d}%"
            if self.archives:
                text += f"  {done/2**20:.1f}/{self.total/2**20:.1f} MiB  {self.index}/{self.archives}"
            else:
                text += f"  {done:,}/{self.total:,} files"
            if now - self.changed >= 10:
                text += f"  unchanged {duration(now-self.changed)}"
            elif elapsed >= 2 and 0 < pct < 100 and done < self.total:
                remaining = max(1, round(elapsed * (self.total-done) / done))
                text += f"  ~{duration(remaining)} left"
        if self.plain:
            print(text, flush=True)
        else:
            text = text[:max(1, shutil.get_terminal_size().columns - 1)]
            print("\r" + text.ljust(self.width), end="", flush=True)
            self.width = len(text)

    def _finish(self):
        if self.label:
            if not self.plain or self.total or time.monotonic() - self.since >= 1:
                self._render()
            if not self.plain:
                print(flush=True)
            self.label = None
            self.width = 0
