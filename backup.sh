#!/usr/bin/env bash
set -euo pipefail
cd /opt/finance-ai
exec /opt/finance-ai/.venv/bin/python /opt/finance-ai/backup_local.py
