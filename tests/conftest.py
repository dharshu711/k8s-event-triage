"""Shared fixtures for tests."""

from __future__ import annotations

import os

import pytest

TEST_CASES_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "test-cases")


@pytest.fixture
def test_cases_dir() -> str:
    return TEST_CASES_DIR


def scenario_path(filename: str) -> str:
    return os.path.join(TEST_CASES_DIR, filename)
