@echo off
REM One-command local start (Windows)
python -m venv .venv
call .venv\Scripts\activate
pip install -q -r requirements.txt
streamlit run app.py
pause
