PY ?= python3

setup:
	$(PY) -m pip install -r requirements.txt

data:
	$(PY) scripts/build_data.py

index:
	$(PY) scripts/build_index.py

test:
	$(PY) -m pytest -q

eval:
	$(PY) scripts/run_eval.py

redteam:
	$(PY) scripts/run_redteam.py

app:
	$(PY) -m streamlit run fraudcopilot/ui/app.py

.PHONY: setup data index test eval redteam app
