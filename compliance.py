"""TCPA compliance gate for outbound cold calls.

Three hard checks before any call is placed:
1. Internal suppression (DNC requests, unsubscribes)
2. Federal DNC registry (stubbed — integrate a real provider in production)
3. TCPA time windows (8am–9pm in recipient's local time)

Plus a flag for two-party consent states so the prompt includes recording
disclosure at the top of the call.
"""

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

SUPPRESSION_FILE = Path(__file__).parent / "suppression.txt"


def _load_suppression() -> set[str]:
    if not SUPPRESSION_FILE.exists():
        return set()
    return {
        line.strip()
        for line in SUPPRESSION_FILE.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    }


SUPPRESSION = _load_suppression()

TWO_PARTY_CONSENT_STATES = {
    "CA", "FL", "PA", "WA", "IL", "MD", "MT", "NH", "NV", "MA", "CT", "MI",
}


def on_federal_dnc(phone: str) -> bool:
    # STUB. Integrate a real DNC provider in production.
    # Returning False here means every number passes the federal check —
    # never ship this to production without a real integration.
    return False


def compliance_gate(lead: dict) -> tuple[bool, str]:
    phone = lead.get("phone", "").strip()
    if not phone:
        return False, "missing phone"

    if phone in SUPPRESSION:
        return False, "internal DNC"

    if on_federal_dnc(phone):
        return False, "federal DNC"

    tz_name = lead.get("timezone", "America/New_York")
    try:
        local_hour = datetime.now(ZoneInfo(tz_name)).hour
    except Exception:
        return False, f"invalid timezone {tz_name}"

    if local_hour < 8 or local_hour >= 21:
        return False, f"outside TCPA window ({local_hour}:00 local)"

    state = (lead.get("state") or "").upper()
    if state in TWO_PARTY_CONSENT_STATES:
        lead["needs_recording_disclosure"] = True

    return True, "ok"


def add_to_suppression(phone: str) -> None:
    """Append a phone number to the suppression list immediately."""
    phone = phone.strip()
    if not phone:
        return
    SUPPRESSION.add(phone)
    with SUPPRESSION_FILE.open("a") as f:
        f.write(phone + "\n")
