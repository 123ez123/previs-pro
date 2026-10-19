#!/usr/bin/env bash
# 兼容旧入口；所有工具路径由脚本自身定位。
set -euo pipefail
T="$(cd "$(dirname "$0")" && pwd)"
exec "${PREVIS_PYTHON:-python3}" "$T/pipeline.py" "$@"
