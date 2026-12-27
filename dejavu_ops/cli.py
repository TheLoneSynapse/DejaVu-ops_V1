"""Console entry point (`dejavu-guardrail`) delegating to the extended toolkit CLI."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import List, Optional

import yaml

from .client import DejaVuClient
from .extensions import AuthorizationError, DejaVuError
from .guardrails import GuardrailRegistry


def _print_json(data: object) -> None:
    print(json.dumps(data, indent=2, sort_keys=True))


def run_toolkit_command(args) -> int:
    """Handle Phase 4 toolkit subcommands (never prints secret values)."""
    state_dir = Path(args.state_dir)
    if args.command == "config-check":
        env_keys = (
            "API_ACCESS_TOKEN",
            "ADMIN_API_TOKEN",
            "EXPERIENCE_REVIEW_SECRET",
            "NOTIFICATION_SECRET",
            "SUPABASE_URL",
            "SUPABASE_SERVICE_KEY",
            "GEMINI_API_KEY",
            "HINDSIGHT_BASE_URL",
            "HINDSIGHT_API_KEY",
            "OLLAMA_BASE_URL",
        )
        present = {k: bool((os.environ.get(k) or "").strip()) for k in env_keys}
        payload = {
            "ok": True,
            "mode": "offline-ready",
            "configured_flags": present,
            "note": "Boolean presence flags only; secret values are never printed.",
        }
        _print_json(payload)
        return 0

    if args.command == "health":
        import dejavu_ops

        state_writable = True
        try:
            state_dir.mkdir(parents=True, exist_ok=True)
            probe = state_dir / ".health_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        except OSError:
            state_writable = False
        payload = {
            "status": "healthy" if state_writable else "degraded",
            "sdk_version": dejavu_ops.__version__,
            "python": sys.version.split()[0],
            "pyyaml": getattr(yaml, "__version__", "unknown"),
            "state_dir": str(state_dir),
            "state_writable": state_writable,
            "registered_guardrail_classes": GuardrailRegistry().classes(),
        }
        _print_json(payload)
        return 0 if state_writable else 2

    client = DejaVuClient(state_dir=state_dir)

    if args.command == "ingest":
        try:
            raw = json.loads(Path(args.file).read_text(encoding="utf-8"))
            rec = client.register_incident(raw)
        except Exception as exc:
            _print_json({"error": str(exc)})
            return 2
        _print_json({"ingested": True, "incident_id": rec.incident_id, "scope": f"{rec.service}/{rec.environment}"})
        return 0

    if args.command == "retrieve":
        try:
            res = client.retrieve({
                "service": args.service,
                "environment": args.environment,
                "query_text": args.query,
                "error_signatures": args.signature or [],
                "technology_tags": args.tag or [],
                "top_k": args.top_k,
            })
        except Exception as exc:
            _print_json({"error": str(exc)})
            return 2
        _print_json({
            "abstained": res.abstained,
            "abstention_reason": res.abstention_reason,
            "retrieval_mode": res.retrieval_mode,
            "candidates_excluded_scope": res.candidates_excluded_scope,
            "latency_ms": res.latency_ms,
            "recommendations": [r.model_dump(mode="json") for r in res.recommendations],
        })
        return 0

    if args.command == "feedback":
        try:
            if args.revert:
                ok = client.revert_feedback(
                    args.revert,
                    admin_authorized=bool(os.environ.get("ADMIN_API_TOKEN") or args.local_admin),
                )
                _print_json({"reverted": ok, "feedback_id": args.revert})
                return 0 if ok else 1
            entry, is_dup = client.submit_feedback(
                incident_id=args.incident_id,
                actor_id=args.actor,
                service=args.service,
                environment=args.environment,
                vote=args.vote,
                action_outcome=args.outcome,
            )
            delta, count = client.feedback.adjustment_for(entry.incident_id, entry.service, entry.environment)
            _print_json({
                "feedback_id": entry.feedback_id,
                "duplicate": is_dup,
                "net_adjustment": delta,
                "active_vote_count": count,
            })
            return 0
        except AuthorizationError as exc:
            _print_json({"error": str(exc)})
            return 2
        except DejaVuError as exc:
            _print_json({"error": str(exc)})
            return 2

    if args.command == "export":
        payload = {
            "records": [r.model_dump(mode="json") for r in client.memory_store.all_records()],
            "feedback": [e.__dict__ for e in client.feedback.all_entries()],
        }
        rendered = client.export_json(payload, output_path=args.output)
        if not args.output:
            print(rendered, end="")
        else:
            _print_json({"exported": True, "output": str(args.output)})
        return 0

    if args.command == "eval":
        import shutil
        import subprocess
        import tempfile

        checkout = Path(args.checkout).resolve() if args.checkout else Path(__file__).resolve().parents[1]
        source = checkout / "evals"
        files = (
            ("run_eval.py", "dataset_dev.json", "dataset_heldout.json")
            if args.suite == "v1" else ("run_eval_v2.py", "dataset_heldout_v2.json")
        )
        if not all((source / name).is_file() for name in files):
            _print_json({"error": "Provide --checkout pointing to a trusted DejaVu Ops benchmark source checkout."})
            return 2
        with tempfile.TemporaryDirectory(prefix="dejavu-eval-") as workspace:
            copied = Path(workspace) / "evals"
            copied.mkdir()
            for name in files:
                shutil.copyfile(source / name, copied / name)
            result = subprocess.run([sys.executable, str(copied / files[0])], cwd=workspace, check=False)
            if result.returncode == 0 and args.output:
                shutil.copytree(copied / "results", Path(args.output), dirs_exist_ok=True)
            return result.returncode

    if args.command == "eval-rule":
        try:
            rule = json.loads(Path(args.rule_file).read_text(encoding="utf-8"))
            content = Path(args.target).read_text(encoding="utf-8")
            verdict = client.evaluate_guardrail(rule, path=args.target, content=content)
        except Exception as exc:
            _print_json({"error": str(exc)})
            return 2
        _print_json(verdict)
        return {"PASS": 0, "FAIL": 1}.get(verdict.get("verdict"), 2)

    return 2


def main(argv: Optional[List[str]] = None) -> int:
    """Entry point for installed `dejavu-guardrail` console script."""
    repo_cli = Path(__file__).resolve().parents[1] / "tools" / "dejavu_guardrail.py"
    if repo_cli.is_file():
        import importlib.util

        spec = importlib.util.spec_from_file_location("dejavu_repo_cli", repo_cli)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.main(argv)

    # Installed wheel standalone mode: expose toolkit commands cleanly.
    import argparse

    parser = argparse.ArgumentParser(prog="dejavu-guardrail", description="DejaVu Ops toolkit CLI")
    sub = parser.add_subparsers(dest="command", required=True)
    _add_toolkit_subparsers(sub)
    args = parser.parse_args(argv)
    return run_toolkit_command(args)


def _add_toolkit_subparsers(sub) -> None:
    cc = sub.add_parser("config-check", help="report boolean configuration presence (never prints secrets)")
    cc.add_argument("--state-dir", default=".dejavu/state")

    hl = sub.add_parser("health", help="diagnostic offline health check")
    hl.add_argument("--state-dir", default=".dejavu/state")

    ing = sub.add_parser("ingest", help="register an IncidentMemoryRecord JSON file")
    ing.add_argument("--file", required=True)
    ing.add_argument("--state-dir", default=".dejavu/state")

    ret = sub.add_parser("retrieve", help="retrieve strictly scoped historical evidence")
    ret.add_argument("--service", required=True)
    ret.add_argument("--environment", required=True)
    ret.add_argument("--query", required=True)
    ret.add_argument("--signature", action="append", default=[])
    ret.add_argument("--tag", action="append", default=[])
    ret.add_argument("--top-k", type=int, default=3)
    ret.add_argument("--state-dir", default=".dejavu/state")

    fb = sub.add_parser("feedback", help="submit or revert scoped feedback")
    fb.add_argument("--state-dir", default=".dejavu/state")
    fb.add_argument("--incident-id", default="")
    fb.add_argument("--actor", default="developer")
    fb.add_argument("--service", default="")
    fb.add_argument("--environment", default="")
    fb.add_argument("--vote", choices=["useful", "irrelevant"], default="useful")
    fb.add_argument("--outcome", choices=["succeeded", "unverified", "failed"], default="unverified")
    fb.add_argument("--revert", default=None, help="feedback_id to revert (requires ADMIN_API_TOKEN or --local-admin)")
    fb.add_argument("--local-admin", action="store_true", help="authorize revert in isolated local mode")

    exp = sub.add_parser("export", help="export credential-redacted local memory and feedback JSON")
    exp.add_argument("--state-dir", default=".dejavu/state")
    exp.add_argument("--output", default=None)

    ev = sub.add_parser("eval", help="run offline retrieval benchmark harness")
    ev.add_argument("--checkout", help="trusted repository checkout containing benchmark inputs")
    ev.add_argument("--output", help="directory to copy generated reports to")
    ev.set_defaults(state_dir=".dejavu/state")
    ev.add_argument("--suite", choices=["v1", "v2"], default="v2")

    er = sub.add_parser("eval-rule", help="evaluate any pluggable guardrail rule JSON against a target file")
    er.add_argument("--state-dir", default=".dejavu/state")
    er.add_argument("--rule-file", required=True)
    er.add_argument("--target", required=True)
