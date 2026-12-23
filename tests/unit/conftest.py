"""Importing helper.main scrubs os.environ (H7: the helper keeps only its allow-list). Import it once
here, before any test module does, and give the test process its own environment back."""
import os

import pytest

_saved = dict(os.environ)
import helper.main  # noqa: E402,F401
os.environ.clear()
os.environ.update(_saved)


class RealExitReached(BaseException):
    """HC1: not an Exception, so no crash wrapper (`except Exception`) can swallow it."""


@pytest.fixture(autouse=True, scope="session")
def _no_real_exit():
    """HC1: a test that reaches the helper's real exit fails, instead of ending pytest with exit 0. Limit (accepted,
    fail-closed): the raise leaves the exit lock held, so a second test reaching the real shutdown in the same run
    hangs instead of failing, and the gate never passes."""
    real = os._exit

    def refuse(code):
        raise RealExitReached(f"os._exit({code}) reached in the pytest process: stub shutdown")
    os._exit = refuse
    yield
    os._exit = real
