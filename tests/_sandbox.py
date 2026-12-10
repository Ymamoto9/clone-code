# -*- coding: utf-8 -*-
"""Где тестам держать свои данные: KLOD_TEST_ROOT или <Temp>\\klod_test — вместо личных путей автора.

    TEST_ROOT  — песочница тестового проекта test_klod
    SANDBOX    — общая папка (логи, пробные файлы)

Импорт: из tests/*.py — `from _sandbox import TEST_ROOT`; из корневых test_*.py — `from tests._sandbox import ...`.
"""
import os
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SANDBOX = os.environ.get("KLOD_TEST_ROOT") or os.path.join(tempfile.gettempdir(), "klod_test")
TEST_ROOT = os.path.join(SANDBOX, "test_klod")
os.makedirs(TEST_ROOT, exist_ok=True)
