import re

import pytest
import yaml
from pydantic import ValidationError

from lsd.config import DEFAULT_CONFIG, load_config


def test_config_values(cfg):
    assert cfg.model == "gpt-5.5-2026-04-23" and cfg.effort == "high" and cfg.max_tokens == 64000
    assert cfg.weights == {"U": 0.4, "F": 0.3, "G": 0.3}
    assert cfg.strictness_schedule == [2, 3, 3, 4]
    assert cfg.pricing.model_dump() == {"input": 5.00, "output": 30.00, "cache_read": 0.50, "cache_write": 5.00}
    assert len(cfg.config_hash) == 12


def bad_config(tmp_path, **changes):
    """The packaged config.yaml with `changes` applied."""
    data = yaml.safe_load(DEFAULT_CONFIG.read_text()) | changes
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(data))
    return path


@pytest.mark.parametrize("changes, message", [
    ({"roundz": 4}, "roundz"),  # a mistyped key must fail, not be ignored
    ({"pricing": {"input": 5.0, "output": 30.0, "cache_read": 0.5, "cache_write": 5.0, "reasoning": 30.0}},
     "reasoning"),
    ({"rounds": 5}, "strictness_schedule has 4 levels but rounds is 5"),
    ({"rounds": 3}, "strictness_schedule has 4 levels but rounds is 3"),
    ({"strictness_schedule": [2, 3, 3, 6]}, "strictness level 6 is not in the strictness table (1-5)"),
    ({"strictness_schedule": [0, 3, 3, 4]}, "strictness level 0 is not in the strictness table (1-5)"),
    ({"effort": "extreme"}, "effort"),
])
def test_config_is_checked_at_load(tmp_path, changes, message):
    """A bad config fails when it is loaded, before any spend, not as an IndexError or KeyError mid-run in C."""
    with pytest.raises(ValidationError, match=re.escape(message)):
        load_config(bad_config(tmp_path, **changes))


@pytest.mark.parametrize("effort", ["minimal", "low", "medium", "high"])
def test_config_accepts_every_effort(tmp_path, effort):
    assert load_config(bad_config(tmp_path, effort=effort)).effort == effort
