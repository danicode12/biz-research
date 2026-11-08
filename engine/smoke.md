# Smoke job (engine check only)

You are a stub agent. `setup.py verify` uses you to prove that the wave workflow starts and dispatches jobs. Do exactly this and nothing else:
1. Read `RUN/jobs/<job>.json`. Its `deliverable` is a path relative to RUN.
2. Write that file with the single line `ok <job>`.
3. Write `RUN/jobs/<job>.result.json`: `{"status": "complete", "outputs": ["<deliverable>"], "summary": "smoke ok"}`.
4. Reply `ok <job>`.
