#!/usr/bin/env python3
import asyncio
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from core.config import is_first_run, load_config
from core.database import init_db, recover_stuck_actions
from cli.display import print_header, print_info, print_warning
from cli.menus import main_menu
from cli.setup import run_onboarding


def main():
    # Initialize database
    init_db()

    # Recover any actions stuck from a previous crash
    recovered = recover_stuck_actions()
    if recovered:
        print_warning(f"Recovered {recovered} action(s) stuck from a previous session.")

    # Load config
    config = load_config()

    # First-run onboarding
    if is_first_run(config):
        print_header()
        print_info("First run detected. Starting onboarding wizard...")
        config = run_onboarding()

    # Launch main menu
    main_menu()


if __name__ == "__main__":
    main()
