"""Run the server:  python -m hostel_mcp   (add --reset to restore the mock data first)"""

import argparse
import logging

import uvicorn

from hostel_mcp.config import get_server_settings
from hostel_mcp.repository import BookingRepository
from hostel_mcp.server import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="Sunrise Hostel MCP server")
    parser.add_argument("--reset", action="store_true", help="restore data/bookings.runtime.json from data/guests.json")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    settings = get_server_settings()
    if args.reset:
        BookingRepository(settings.data_path, settings.seed_path, settings.current_date()).reset()
    logging.getLogger("hostel_mcp").info(
        "Serving bookings from %s (today=%s) on http://%s:%s/mcp",
        settings.data_path, settings.current_date(), settings.host, settings.port,
    )
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port)


if __name__ == "__main__":
    main()
