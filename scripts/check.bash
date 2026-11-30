#!/usr/bin/env bash
#desc           :Runs every gate: runtime reference, lock check, format, lint, type check, import contracts, and the unit tests with coverage.
#===============================================================================

set -euo pipefail

readonly RUNTIME_REFERENCE='^  "music-manager-runtime @ git\+https://github\.com/exbotanical/music-manager-runtime@v[0-9]+\.[0-9]+\.[0-9]+",?$'
readonly RUNTIME_SOURCE='^[[:space:]]*"?music-manager-runtime"?[[:space:]]*='

die() {
  printf '%s\n' "$@" >&2
  exit 1
}

# Installs on other machines fetch the runtime from its release tag on GitHub, so
# neither a branch, a commit, nor a [tool.uv.sources] path may replace the tag.
check_runtime_reference() {
  grep -Eq -- "$RUNTIME_REFERENCE" pyproject.toml ||
    die "pyproject.toml: music-manager-runtime must be a git reference to a release tag"
  if grep -Eq -- "$RUNTIME_SOURCE" pyproject.toml; then
    die "pyproject.toml: [tool.uv.sources] must not replace music-manager-runtime"
  fi
}

main() {
  local root
  root=$(CDPATH="" cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
  cd -- "$root"
  check_runtime_reference
  uv lock --check
  uv run --frozen ruff format --check .
  uv run --frozen ruff check .
  uv run --frozen basedpyright
  uv run --frozen lint-imports
  uv run --frozen pytest --cov --cov-report=term-missing
}

main "$@"
