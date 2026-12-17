#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OVERLAY_DIR="${ROOT_DIR}/overlay"
TESTS_DIR="${ROOT_DIR}/tests"

export QAS_MAIN_PATH="${OVERLAY_DIR}/quark_auto_save.py"
export QAS_BACKEND_PATH="${OVERLAY_DIR}/app/run.py"
export QAS_RUN_PATH="${OVERLAY_DIR}/app/run.py"
export QAS_APP_ROOT="${OVERLAY_DIR}"
export ALIST_PLUGIN_PATH="${OVERLAY_DIR}/plugins/alist_sync.py"
export QAS_INDEX_HTML="${OVERLAY_DIR}/app/templates/index.html"
export PYTHONPATH="${OVERLAY_DIR}:${PYTHONPATH:-}"

echo "==> Running Python unit tests..."
python3 -m unittest "${TESTS_DIR}/test_alist_sync.py"
python3 -m unittest "${TESTS_DIR}/test_scheduled_alist_sync.py"
python3 -m unittest "${TESTS_DIR}/test_regex_presets.py"
python3 -m unittest "${TESTS_DIR}/test_media_filters.py"
python3 -m unittest "${TESTS_DIR}/test_transfer_preview.py"
python3 "${TESTS_DIR}/test_tv_regex_config.py"

echo "==> Running Node.js UI & template tests..."
node "${TESTS_DIR}/test_quick_task_template.js"
node "${TESTS_DIR}/test_quick_task_ui.js"
node "${TESTS_DIR}/test_quick_task_reuses_existing_search.js"
node "${TESTS_DIR}/test_regex_ui.js"
node "${TESTS_DIR}/test_file_selection_ui.js"
node "${TESTS_DIR}/test_quick_flow_ui.js"

echo "==> All local host tests passed!"
echo "    (Container-dependent Flask API tests: test_regex_api.py, test_file_selection.py, test_smart_transfer_engine.py, test_task_suggestions_source_isolation.py)"
