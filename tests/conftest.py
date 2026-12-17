import pytest

from lsd.config import load_config


@pytest.fixture
def cfg():
    return load_config()
