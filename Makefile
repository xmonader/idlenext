# IdleNext Makefile
# Simple commands to run, test, and manage the project
# All commands automatically use a virtual environment

VENV := .venv
PYTHON := $(VENV)/bin/python
PIP := $(VENV)/bin/pip
PYTEST := $(VENV)/bin/pytest
PROJECT := idlenext
# Run GUI tests on a virtual display when available (no windows on the desktop)
XVFB := $(shell command -v xvfb-run >/dev/null 2>&1 && echo "xvfb-run -a")
# Parallel test workers, each with a private X server (tests/conftest.py).
# Without xvfb they would share one desktop, so the tests then run serially.
WORKERS ?= 4
PARALLEL = $(if $(XVFB),-n $(WORKERS))

.PHONY: help run install install-dev uninstall test test-serial test-verbose test-coverage test-core lint format clean clean-all build publish check venv

# Default target
help:
	@echo "IdleNext - A modern Python IDE built with Tkinter"
	@echo ""
	@echo "Usage: make <target>"
	@echo ""
	@echo "Running:"
	@echo "  run              Run IdleNext"
	@echo "  run-file FILE=x  Open a specific file in IdleNext"
	@echo "  run-example      Open the example file"
	@echo ""
	@echo "Installation:"
	@echo "  install          Install IdleNext"
	@echo "  install-dev      Install with development dependencies"
	@echo "  install-all      Install with all optional dependencies"
	@echo "  uninstall        Uninstall IdleNext"
	@echo ""
	@echo "Testing:"
	@echo "  test             Run all tests in parallel (WORKERS=4)"
	@echo "  test-serial      Run all tests in one process"
	@echo "  test-verbose     Run tests with verbose output"
	@echo "  test-coverage    Run tests with coverage report"
	@echo "  test-fast        Run tests without coverage (faster)"
	@echo "  test-core        Test core modules without GUI"
	@echo ""
	@echo "Code Quality:"
	@echo "  lint             Run linter (ruff)"
	@echo "  format           Format code (ruff)"
	@echo "  check            Run all checks (lint + test)"
	@echo ""
	@echo "Building:"
	@echo "  build            Build distribution packages"
	@echo "  publish          Publish to PyPI (requires credentials)"
	@echo ""
	@echo "Cleaning:"
	@echo "  clean            Remove build artifacts and cache"
	@echo "  clean-all        Remove everything including venv"

# Create virtual environment if it doesn't exist
$(VENV)/bin/activate:
	python3 -m venv $(VENV)
	$(PIP) install --upgrade pip

# Shortcut to ensure venv exists
venv: $(VENV)/bin/activate

# Run the application
run: $(VENV)/bin/activate install
	$(PYTHON) -m $(PROJECT)

# Run with a specific file
run-file: $(VENV)/bin/activate install
ifdef FILE
	$(PYTHON) -m $(PROJECT) $(FILE)
else
	@echo "Usage: make run-file FILE=path/to/file.py"
endif

# Run the example file
run-example: $(VENV)/bin/activate install
	$(PYTHON) -m $(PROJECT) examples/hello.py

# Test core functionality without GUI
test-core: $(VENV)/bin/activate install
	@echo "Testing core modules..."
	@$(PYTHON) -c "\
from idlenext.core.settings import Settings; \
from idlenext.core.utils import detect_python; \
from idlenext.services.syntax.themes import get_theme, get_theme_names; \
from idlenext.services.completion.completer import Completer; \
from idlenext.services.debugger.breakpoints import BreakpointManager; \
from idlenext.ui.symbol_browser import SymbolExtractor; \
print('All core imports successful'); \
c = Completer(); \
comps = c.get_completions('pri', 1, 3); \
assert any(x.name == 'print' for x in comps), 'Completion failed'; \
print('Code completion working'); \
ext = SymbolExtractor(); \
syms = ext.extract('def foo(): pass\nclass Bar: pass'); \
assert len(syms) == 2, 'Symbol extraction failed'; \
print('Symbol extraction working'); \
print('Core tests passed!'); \
"

# Installation targets
install: $(VENV)/bin/activate
	$(PIP) install -e .

install-dev: $(VENV)/bin/activate
	$(PIP) install -e ".[dev]"

install-all: $(VENV)/bin/activate
	$(PIP) install -e ".[dev]"

uninstall: $(VENV)/bin/activate
	$(PIP) uninstall -y $(PROJECT)

# Testing targets
test: $(VENV)/bin/activate install-dev
	$(XVFB) $(PYTEST) tests/ $(PARALLEL)

test-serial: $(VENV)/bin/activate install-dev
	$(XVFB) $(PYTEST) tests/

test-verbose: $(VENV)/bin/activate install-dev
	$(XVFB) $(PYTEST) tests/ -v

test-coverage: $(VENV)/bin/activate install-dev
	$(XVFB) $(PYTEST) tests/ --cov=$(PROJECT) --cov-report=term-missing --cov-report=html

test-fast: $(VENV)/bin/activate install-dev
	$(XVFB) $(PYTEST) tests/ -q

# Run a specific test file
test-file: $(VENV)/bin/activate install-dev
ifdef FILE
	$(XVFB) $(PYTEST) $(FILE) -v
else
	@echo "Usage: make test-file FILE=tests/test_settings.py"
endif

# Code quality targets
lint: $(VENV)/bin/activate install-dev
	$(VENV)/bin/ruff check $(PROJECT) tests

format: $(VENV)/bin/activate install-dev
	$(VENV)/bin/ruff format $(PROJECT) tests
	$(VENV)/bin/ruff check --fix $(PROJECT) tests

check: lint test
	@echo "All checks passed!"

# Build targets
build: $(VENV)/bin/activate clean
	$(PIP) install -q build
	$(PYTHON) -m build

publish: build
	$(PIP) install -q twine
	$(PYTHON) -m twine upload dist/*

# Cleaning targets
clean:
	rm -rf build/
	rm -rf dist/
	rm -rf *.egg-info/
	rm -rf $(PROJECT).egg-info/
	rm -rf .pytest_cache/
	rm -rf htmlcov/
	rm -rf .coverage
	rm -rf .ruff_cache/
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true
	find . -type f -name "*.pyo" -delete 2>/dev/null || true

clean-all: clean
	rm -rf $(VENV)/

# Development helpers
shell: $(VENV)/bin/activate install
	$(PYTHON)

# Show project info
info: $(VENV)/bin/activate
	@echo "Project: $(PROJECT)"
	@echo "Python: $$($(PYTHON) --version)"
	@echo "Pip: $$($(PIP) --version)"
	@echo "Venv: $(VENV)"
	@echo ""
	@echo "Installed packages:"
	@$(PIP) list 2>/dev/null | grep -E "^(idlenext|jedi|pytest)" || echo "  (not installed yet - run 'make install')"
