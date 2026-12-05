"""CLI utility to seed or reset InterviewFlow sample data."""

import argparse
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import SessionLocal  # noqa: E402
from app.seed import seed_database  # noqa: E402
from app.services.panel_service import setup_panel_demo_scenario  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed or reset InterviewFlow sample data")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Clear all existing rows before reloading sample data",
    )
    parser.add_argument(
        "--panel-demo",
        action="store_true",
        help="Set up or reset the repeatable 3-interviewer panel interview demo scenario",
    )
    args = parser.parse_args()

    db = SessionLocal()
    try:
        result = seed_database(db, reset=args.reset)
        print("Sample data operation complete:", result)
        if args.panel_demo:
            demo = setup_panel_demo_scenario(db)
            print("Panel demo ready:", demo)
    finally:
        db.close()


if __name__ == "__main__":
    main()
