"""Optional browser dependency, checked once for the review browser suite."""
import pytest

from review_browser import find_chromium


@pytest.fixture(scope='session')
def chromium():
    executable = find_chromium()
    if executable is None:
        pytest.skip('review browser: install Chromium and put chromium on PATH')
    return executable
