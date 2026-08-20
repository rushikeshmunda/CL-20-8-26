#!/usr/bin/env bash
# One-command local start (Linux / macOS)
set -e
python3 -m venv .venv 2>/dev/null || true
source .venv/bin/activate
pip install -q -r requirements.txt
streamlit run app.py
