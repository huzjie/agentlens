.PHONY: test doctor fast all health audit

test:
	python -m unittest discover -s tests -q

doctor:
	python -m agentlens doctor

fast:
	python scripts/verify_all.py --fast

all:
	python scripts/verify_all.py

health:
	python tools/healthcheck.py

audit:
	python tools/audit_report.py --write
