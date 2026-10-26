"""Tests for the Agent-Directed Research Graph Protocol."""

import os

# Every test run checks that no caller mutates a cached evidence view in place.
os.environ.setdefault("SPIRAL_CHECK_VIEW_CACHE", "1")
