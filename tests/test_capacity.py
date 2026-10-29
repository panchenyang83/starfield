"""Concurrency numbers are derived from the process model, not hard-coded.

The gates used to say "4 worker slots" and "1 heavy slot", which was written for
the single-threaded wsgiref era.  Under gunicorn that refused 12 of 16 workable
requests.  These numbers now come from starfield.capacity, and this module pins
the derivation and the environment overrides.
"""
import importlib
import os
import unittest
from unittest import mock

from starfield import capacity, gate

ENV = ["STARFIELD_WORKERS", "STARFIELD_THREADS", "STARFIELD_WORKER_LIMIT",
       "STARFIELD_HEAVY_LIMIT", "STARFIELD_AUTH_LIMIT"]


class CapacityTests(unittest.TestCase):
    def setUp(self):
        self.saved = {name: os.environ.pop(name, None) for name in ENV}

    def tearDown(self):
        for name, value in self.saved.items():
            os.environ.pop(name, None)
            if value is not None:
                os.environ[name] = value
        # Leave the imported modules on their default numbers after the reload test.
        importlib.reload(gate)

    def test_worker_slots_cover_every_gunicorn_thread(self):
        self.assertEqual(capacity.threads(), 4)
        self.assertEqual(capacity.workers(), max(2, min(4, os.cpu_count() or 2)))
        self.assertEqual(capacity.worker_slots(),
                         max(4, capacity.workers() * capacity.threads()))

    def test_the_numbers_follow_the_environment(self):
        with mock.patch.dict(os.environ, {"STARFIELD_WORKERS": "3",
                                          "STARFIELD_THREADS": "2"}):
            self.assertEqual(capacity.workers(), 3)
            self.assertEqual(capacity.threads(), 2)
            self.assertEqual(capacity.worker_slots(), 6)
            self.assertEqual(capacity.heavy_slots(), 2)

    def test_an_explicit_limit_wins_over_the_derivation(self):
        with mock.patch.dict(os.environ, {"STARFIELD_WORKERS": "3",
                                          "STARFIELD_THREADS": "2",
                                          "STARFIELD_WORKER_LIMIT": "7",
                                          "STARFIELD_HEAVY_LIMIT": "3",
                                          "STARFIELD_AUTH_LIMIT": "1"}):
            self.assertEqual(capacity.worker_slots(), 7)
            self.assertEqual(capacity.heavy_slots(), 3)
            self.assertEqual(capacity.auth_slots(), 1)

    def test_a_bad_value_falls_back_to_the_default(self):
        for value in ("", "abc", "0", "-2", "2.5"):
            with mock.patch.dict(os.environ, {"STARFIELD_WORKERS": value,
                                              "STARFIELD_HEAVY_LIMIT": value}):
                self.assertEqual(capacity.workers(), max(2, min(4, os.cpu_count() or 2)),
                                 value)
                self.assertEqual(capacity.heavy_slots(), 2, value)

    def test_the_gates_take_their_limits_from_the_same_place(self):
        self.assertEqual(gate.WORKER.limit, capacity.worker_slots())
        self.assertEqual(gate.HEAVY.limit, capacity.heavy_slots())
        self.assertEqual(gate.AUTH.limit, capacity.auth_slots())

    def test_a_reload_picks_up_a_new_process_model(self):
        with mock.patch.dict(os.environ, {"STARFIELD_WORKERS": "3",
                                          "STARFIELD_THREADS": "2"}):
            reloaded = importlib.reload(gate)
            self.assertEqual(reloaded.WORKER.limit, 6)
            self.assertEqual(reloaded.HEAVY.limit, 2)
            self.assertEqual(reloaded.AUTH.limit, 2)


if __name__ == "__main__":
    unittest.main()
