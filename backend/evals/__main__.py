"""CLI: ``python -m evals run|list``. See ``evals/__init__.py``."""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path


def _isolate(workdir: Path) -> str:
    """Point the app at a throwaway database before anything imports ``app.db``. Returns the app's own DB URL."""
    if "app.db" in sys.modules:
        # app.db builds its engine at import time; a run would then reset the app's own database, not a throwaway one
        raise RuntimeError("app.db was imported before the eval database was isolated, so this run would wipe the "
                           "app's own database. Import only evals.__main__ and let main() load the rest.")
    from app.config import get_settings

    store_url = get_settings().database_url
    os.environ["DATABASE_URL"] = f"sqlite:///{(workdir / 'eval.db').as_posix()}"
    os.environ["PATCHES_DIR"] = str(workdir / "patches")
    os.environ["GITHUB_TOKEN"] = ""  # evals never open real pull requests
    os.environ["FOLLOWUP_SCHEDULER"] = "false"
    get_settings.cache_clear()
    return store_url


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m evals", description="CredResolve evaluation harness")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run scenarios")
    r.add_argument("--mode", choices=["scripted", "live"], default="scripted")
    r.add_argument("--only", nargs="*", default=None, help="scenario ids (default: all)")
    r.add_argument("--label", default="")
    r.add_argument("--report", action="store_true", help="rewrite docs/EVAL_RESULTS.md and evals/results/latest.json")
    r.add_argument("--store-url", default=None, help="database for results (default: the app's DATABASE_URL)")
    r.add_argument("--no-store", action="store_true", help="don't write results to a database")
    r.add_argument("--run-id", type=int, default=None, help="existing eval_runs row to fill (used by the API)")
    r.add_argument("--workdir", default=None, help="where the throwaway eval database lives")
    r.add_argument("--no-judge", action="store_true", help="skip the LLM judge in live mode")
    r.add_argument("--json", default=None, help="also write the full run (results, transcripts) to this JSON file")
    r.add_argument("--strict", action="store_true", help="exit 1 when any scenario fails (CI regression gate)")
    sub.add_parser("list", help="list scenarios")
    args = p.parse_args(argv)

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    if args.cmd == "list":
        from .scenario import load_all

        for s in load_all():
            print(f"{s.id:32} {s.category:9} {'replay' if s.replay else 'live  '}  {s.title}")
        return 0

    workdir = Path(args.workdir or tempfile.mkdtemp(prefix="credresolve-evals-"))
    workdir.mkdir(parents=True, exist_ok=True)
    default_store = _isolate(workdir)

    from app.config import get_settings

    from . import report, runner
    from .scenario import by_id
    from .store import Store

    s = get_settings()
    if args.mode == "live" and (s.llm_provider != "gemini" or not s.gemini_api_key):
        print("Live mode needs LLM_PROVIDER=gemini and GEMINI_API_KEY. Use --mode scripted without a key.")
        return 2
    scenarios = by_id(args.only)
    config = {"mode": args.mode, "agent": s.llm_model_agent, "cheap": s.llm_model_cheap, "strong": s.llm_model_strong,
              "scenarios": [x.id for x in scenarios]}
    label = args.label or f"{args.mode} · {datetime.now(UTC):%d %b %Y %H:%M} UTC"
    store = None if args.no_store else Store(args.store_url or default_store)
    run_id = store.start(args.run_id, label, config, len(scenarios)) if store else None
    started = datetime.now(UTC)

    results = []
    try:
        for i, sc in enumerate(scenarios, 1):
            res = runner.run_scenario(sc, args.mode, judge=False if args.no_judge else None)
            results.append(res)
            print(f"[{i:>2}/{len(scenarios)}] {res.status:7} {sc.id} {res.note}", flush=True)
            if store:
                store.add_result(run_id, res.to_dict(), i)
        summary = runner.summarise(results, args.mode)
    except BaseException as exc:
        if store and run_id:
            store.fail(run_id, f"{type(exc).__name__}: {exc}")
        raise
    if store:
        store.finish(run_id, summary)
    payload = {"label": label, "config": config, "summary": summary, "started_at": started.isoformat(),
               "finished_at": datetime.now(UTC).isoformat(), "results": [r.to_dict() for r in results]}
    if args.json:
        import json

        Path(args.json).write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    if args.report:
        report.write(payload, scenarios)
        print(f"Wrote {report.REPORT_MD} and evals/results/latest.json")
    print(f"Passed {summary['passed']}/{summary['ran']} (skipped {summary['skipped']}, errors {summary['errors']})")
    bad = summary["errors"] + (summary["failed"] if args.strict else 0)
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
