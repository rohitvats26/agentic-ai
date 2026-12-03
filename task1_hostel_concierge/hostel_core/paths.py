"""Where the project's sample data lives: ONE shared `data/` folder at the project root.

    nagp-agentic-ai-assignment/
        data/guests.json            Task 1 mock bookings (pristine; never edited by the app)
        data/bookings.runtime.json  Task 1 working copy the server creates and edits (git-ignored)
        data/team_directory.csv     Task 2 Team Directory sample data
"""

from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
GUESTS_FILE = DATA_DIR / "guests.json"
RUNTIME_FILE = DATA_DIR / "bookings.runtime.json"
TEAM_DIRECTORY_FILE = DATA_DIR / "team_directory.csv"
