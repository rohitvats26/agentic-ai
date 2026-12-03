"""Booking storage. The MCP server is the only component that touches this file."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
from datetime import date, timedelta
from pathlib import Path

from hostel_core.models import Booking


SEED_ANCHOR_DEFAULT = "2026-11-20"  # the day the seed's dates are written for, if the file does not say


class BookingRepository:
    """JSON-file store. Writes are atomic and serialised, so a crash never leaves half a file."""

    def __init__(self, data_path: Path, seed_path: Path, today: date | None = None) -> None:
        """`today` makes the sample bookings follow the (real or fixed) current date: the working copy is created
        from the seed with every date shifted so the seed's anchor day becomes `today`, and it is re-created when the
        day changes. Without `today` the seed is copied unchanged (used by tests that need the exact seed dates)."""
        self.data_path = Path(data_path)
        self.seed_path = Path(seed_path)
        self.today = today
        self._lock = threading.Lock()
        if not self.data_path.exists() or self._is_stale():
            self.reset()

    def _is_stale(self) -> bool:
        if self.today is None:
            return False
        try:
            raw = json.loads(self.data_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return True
        return raw.get("seeded_for") != self.today.isoformat()

    def reset(self) -> None:
        """Restore the working file from the seed (used on first start and by the UI reset)."""
        if not self.seed_path.exists():
            raise FileNotFoundError(
                f"Mock data not found at {self.seed_path}. The project keeps all sample data in the shared "
                "'data/' folder next to the task folders; keep that folder when you move or zip the project."
            )
        with self._lock:
            self.data_path.parent.mkdir(parents=True, exist_ok=True)
            if self.today is None:
                shutil.copyfile(self.seed_path, self.data_path)
                return
            seed = json.loads(self.seed_path.read_text(encoding="utf-8"))
            anchor = date.fromisoformat(seed.get("seed_anchor_date") or SEED_ANCHOR_DEFAULT)
            shift = timedelta(days=(self.today - anchor).days)
            for guest in seed["guests"]:
                for key in ("check_in_date", "checkout_date"):
                    guest[key] = (date.fromisoformat(guest[key]) + shift).isoformat()
            seed["seeded_for"] = self.today.isoformat()
            self._write(seed)

    def _read_all(self) -> list[Booking]:
        raw = json.loads(self.data_path.read_text(encoding="utf-8"))
        return [Booking.model_validate(item) for item in raw["guests"]]

    def get(self, guest_id: str) -> Booking | None:
        with self._lock:
            return next((b for b in self._read_all() if b.guest_id == guest_id), None)

    def save(self, booking: Booking) -> None:
        with self._lock:
            bookings = self._read_all()
            if not any(b.guest_id == booking.guest_id for b in bookings):
                raise KeyError(booking.guest_id)
            updated = [booking if b.guest_id == booking.guest_id else b for b in bookings]
            payload = self._read_raw()
            payload["guests"] = [b.model_dump(mode="json") for b in updated]
            self._write(payload)

    def _read_raw(self) -> dict:
        return json.loads(self.data_path.read_text(encoding="utf-8"))

    def _write(self, payload: dict) -> None:
        handle, temp_name = tempfile.mkstemp(dir=self.data_path.parent, suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as temp_file:
                json.dump(payload, temp_file, indent=2)
            os.replace(temp_name, self.data_path)
        except BaseException:
            Path(temp_name).unlink(missing_ok=True)
            raise
