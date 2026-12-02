from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
	sys.path.insert(0, str(PROJECT_ROOT))

from src.pipeline import main as run_pipeline
from src.query_agent import QueryAgent


def parse_args() -> argparse.Namespace:
	parser = argparse.ArgumentParser(
		prog="python -m app",
		description="Run the CloudNova pipeline and query the curated DuckDB model.",
	)
	parser.add_argument(
		"--skip-pipeline",
		action="store_true",
		help="Skip the startup ingestion run.",
	)
	parser.add_argument(
		"--question",
		help="Ask one question and emit one JSON object.",
	)
	return parser.parse_args()


def print_json(response: dict) -> None:
	print(json.dumps(response, ensure_ascii=False))


def main() -> None:
	args = parse_args()
	if not args.skip_pipeline:
		with contextlib.redirect_stdout(io.StringIO()):
			run_pipeline()

	agent = QueryAgent()
	if args.question is not None:
		print_json(agent.answer(args.question))
		return

	print("CloudNova query agent. Enter 'exit' or 'quit' to leave.")
	while True:
		try:
			question = input("> ").strip()
		except (EOFError, KeyboardInterrupt):
			print()
			break
		if not question:
			continue
		if question.lower() in {"exit", "quit"}:
			break
		print_json(agent.answer(question))


if __name__ == "__main__":
	main()
