"""Tests for sample module."""

import pytest
from sample import (
    BaseService,
    Config,
    UserService,
    calculate_total,
    helper_function,
    process_data,
)


def test_config_defaults():
    config = Config(name="test")
    assert config.value == 42
    assert config.enabled is True


def test_base_service():
    config = Config(name="base")
    service = BaseService(config)
    assert service.get_name() == "base"
    assert service.compute(2, 3) == 5


def test_user_service():
    config = Config(name="user")
    service = UserService(config, "/tmp/db")
    assert service.get_name() == "user"
    assert service.get_user(123) == "user_123"
    assert service.compute(1, 2, 3) == 6


def test_process_data():
    assert process_data(["a", "b", "c"]) == ["A", "B", "C"]
    assert process_data(["a", "", "b"], filter_empty=True) == ["A", "B"]
    assert process_data(["a", "", "b"], filter_empty=False) == ["A", "", "B"]


def test_helper_function():
    assert helper_function(3, 4) == 12


def test_calculate_total():
    assert abs(calculate_total(100) - 110.0) < 1e-10
    assert abs(calculate_total(100, tax=0.2) - 120.0) < 1e-10
    assert abs(calculate_total(100, discount=0.1) - 99.0) < 1e-10


# This test will be removed for S04 testing
def test_to_be_removed():
    assert True


# This test will be skipped for S05 testing
@pytest.mark.skip(reason="Temporarily skipped")
def test_skipped():
    assert False