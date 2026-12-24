# Plume persona verification

.PHONY: verify-personas

verify-personas:
	PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py author
	PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py reviewer
	PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py security
	PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py integrator
	PYTHON_GIL=0 uv run --no-sync python scripts/verify/persona_checks.py downstream $(if $(FURATENA),--furatena $(FURATENA),)
