"""CredResolve evaluation harness.

    cd backend
    python -m evals run                     # scripted mode: the 6 replayable scenarios, no key needed
    python -m evals run --mode live         # all 25 scenarios on the real Gemini models
    python -m evals run --mode live --only m1-dashboard-mismatch u1-whatsapp-template
    python -m evals list                    # the scenario catalogue

Every scenario runs in its own throwaway database (never the app's), the results are
stored in the app database (``eval_runs`` / ``eval_results``) for the /evals screen, and
``--report`` rewrites docs/EVAL_RESULTS.md and evals/results/latest.json.
"""
