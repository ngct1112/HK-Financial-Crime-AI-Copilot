"""Command-line demo: screen a name, score a transaction, ask the policy assistant."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .adverse_media import research
from .api import DEFAULT_DB, serve
from .database import build_database, database_stats, export_web_json, screen_database
from .rag import PolicyIndex
from .risk import assess_transaction
from .screening import screen

ROOT = Path(__file__).resolve().parents[2]


def main() -> None:
    parser = argparse.ArgumentParser(description="HK Financial Crime AI Copilot (synthetic demo)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("screen", help="screen a customer name against the synthetic watchlist")
    p.add_argument("name")

    p = sub.add_parser("risk", help="score a synthetic transaction")
    p.add_argument("--amount", type=float, default=98_500)
    p.add_argument("--country", default="MM")
    p.add_argument("--tx-24h", type=int, default=12)
    p.add_argument("--new-counterparty", action="store_true")

    p = sub.add_parser("ask", help="ask the policy assistant (cited, extractive RAG)")
    p.add_argument("question")

    sub.add_parser("demo", help="run all three capabilities on sample data")
    p = sub.add_parser("build-db", help="download OFAC SDN + UN lists into a real SQLite watchlist database")
    p.add_argument("--db", default=str(DEFAULT_DB))
    p = sub.add_parser("screen-db", help="flag a name against the real watchlist database")
    p.add_argument("name"); p.add_argument("--db", default=str(DEFAULT_DB)); p.add_argument("--threshold", type=float, default=0.78)
    p = sub.add_parser("stats", help="show watchlist database statistics")
    p.add_argument("--db", default=str(DEFAULT_DB))
    p = sub.add_parser("export-web", help="export compact watchlist JSON for the GitHub Pages demo")
    p.add_argument("--db", default=str(DEFAULT_DB)); p.add_argument("--out", default=str(ROOT / "docs" / "watchlist.json"))
    p = sub.add_parser("research", help="adverse-media & entity research (GDELT + DeepSeek, needs DEEPSEEK_API_KEY)")
    p.add_argument("entity"); p.add_argument("--context", default="")
    p = sub.add_parser("serve", help="run the free local flagging API")
    p.add_argument("--db", default=str(DEFAULT_DB)); p.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    watchlist = json.loads((ROOT / "data" / "watchlist.json").read_text())
    policies = {"policies.md": (ROOT / "data" / "policies.md").read_text()}

    if args.command == "screen":
        print(json.dumps([m.to_dict() for m in screen(args.name, watchlist)], indent=2))
    elif args.command == "risk":
        tx = {"amount_hkd": args.amount, "counterparty_country": args.country,
              "tx_count_24h": args.tx_24h, "new_counterparty": args.new_counterparty}
        print(json.dumps(assess_transaction(tx, [2_000, 3_500, 1_800, 4_200, 2_600, 3_100]).to_dict(), indent=2))
    elif args.command == "ask":
        print(json.dumps(PolicyIndex(policies).answer(args.question), indent=2))
    elif args.command == "build-db":
        print(json.dumps(build_database(args.db), indent=2))
    elif args.command == "screen-db":
        print(json.dumps(screen_database(args.db, args.name, threshold=args.threshold), indent=2))
    elif args.command == "stats":
        print(json.dumps(database_stats(args.db), indent=2))
    elif args.command == "export-web":
        print(json.dumps(export_web_json(args.db, args.out), indent=2))
    elif args.command == "research":
        print(json.dumps(research(args.entity, context=args.context), indent=2, ensure_ascii=False))
    elif args.command == "serve":
        serve(args.db, args.port)
    else:
        print("== Name screening: 'Chen Tai Man' (Mandarin romanisation) ==")
        print(json.dumps([m.to_dict() for m in screen("Chen Tai Man", watchlist)], indent=2))
        print("\n== Transaction risk ==")
        tx = {"amount_hkd": 98_500, "counterparty_country": "MM", "tx_count_24h": 12, "new_counterparty": True}
        print(json.dumps(assess_transaction(tx, [2_000, 3_500, 1_800, 4_200, 2_600, 3_100]).to_dict(), indent=2))
        print("\n== Policy assistant ==")
        print(json.dumps(PolicyIndex(policies).answer("When must a name match be escalated?"), indent=2))


if __name__ == "__main__":
    main()
