import os
from pathlib import Path
import platform
import shutil
import threading
import time
import psutil

MIB = 1024 * 1024


class ResourcePause(RuntimeError):
    pass


class ResourceUnavailable(RuntimeError):
    pass


class ResourceGuard:
    def __init__(self, root, config, preflight=True):
        self.root, self.config = Path(root), config
        self.peak_rss = 0
        self.violation = None
        self.last_sample = 0.0
        self.stop_event = threading.Event()
        self.fixed_bytes = sum(p.stat().st_size for p in self.root.rglob("*") if p.is_file() and not p.name.startswith("state.sqlite"))
        try:
            self.process = psutil.Process()
            self.environment = {"system": platform.system(), "release": platform.release(), "architecture": platform.machine(),
                                "python": platform.python_version(), "ram_available": psutil.virtual_memory().available,
                                "disk_free": self.disk_free()}
        except (OSError, psutil.Error) as e:
            raise ResourceUnavailable("RESOURCE_MEASUREMENT_FAILED") from e
        if preflight and self.environment["ram_available"] < config.max_rss_mib * MIB:
            raise ResourcePause("INSUFFICIENT_AVAILABLE_RAM")
        self.check(reserve=config.max_response_bytes * 2)
        self.thread = threading.Thread(target=self._sample_loop, daemon=True)
        self.thread.start()

    def _sample(self):
        if time.monotonic() - self.last_sample < 0.4: return
        self.last_sample = time.monotonic()
        try:
            rss = self.process.memory_info().rss
            for child in self.process.children(recursive=True):
                try: rss += child.memory_info().rss
                except psutil.NoSuchProcess: pass
            self.peak_rss = max(self.peak_rss, rss)
            if rss >= self.config.max_rss_mib * MIB: self.violation = "RSS_LIMIT"
        except (OSError, psutil.Error):
            self.violation = "RESOURCE_MEASUREMENT_FAILED"

    def _sample_loop(self):
        while not self.stop_event.wait(0.5): self._sample()

    def used(self):
        return self.fixed_bytes + sum(p.stat().st_size for p in self.root.glob("state.sqlite*") if p.is_file())

    def disk_free(self):
        # A reparse destination does not exist during preflight. Probe its volume,
        # without counting unrelated files in the existing parent against this run.
        probe = self.root
        while not probe.exists(): probe = probe.parent
        try: return shutil.disk_usage(probe).free
        except OSError as e: raise ResourceUnavailable('RESOURCE_MEASUREMENT_FAILED') from e

    def check(self, reserve=0):
        self._sample()
        if self.violation == "RESOURCE_MEASUREMENT_FAILED": raise ResourceUnavailable(self.violation)
        if self.violation: raise ResourcePause(self.violation)
        if self.disk_free() < self.config.min_free_disk_mib * MIB + reserve:
            raise ResourcePause("DISK_RESERVE")
        if self.used() + reserve > self.config.max_run_disk_mib * MIB:
            raise ResourcePause("RUN_DISK_BUDGET")

    def account(self, size):
        self.fixed_bytes += size

    def close(self):
        self.stop_event.set()
        self.thread.join(timeout=1)


class NoResourceGuard:
    """Explicit test-only injection; never selectable in the CLI."""
    peak_rss = 0
    environment = {"test_double": True}
    def check(self, reserve=0): pass
    def account(self, size): pass
    def close(self): pass
