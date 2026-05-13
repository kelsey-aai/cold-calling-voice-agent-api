"""
Outbound dialer for the cold-calling agent.

Reads leads.csv, runs the compliance gate against each, and places Twilio
outbound calls with concurrency control. Use --dry-run first.
"""

import argparse
import asyncio
import csv
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from twilio.rest import Client

from compliance import compliance_gate

load_dotenv()

TWILIO_SID = os.environ["TWILIO_SID"]
TWILIO_TOKEN = os.environ["TWILIO_TOKEN"]
TWILIO_FROM = os.environ["TWILIO_FROM"]
PUBLIC_URL = os.environ["PUBLIC_URL"]  # e.g. https://your-ngrok-url.ngrok-free.dev

twilio = Client(TWILIO_SID, TWILIO_TOKEN)


def place_call(lead: dict) -> str:
    call = twilio.calls.create(
        to=lead["phone"],
        from_=TWILIO_FROM,
        url=f"{PUBLIC_URL}/twilio/voice?lead_id={lead['lead_id']}",
        machine_detection="Enable",  # Hang up on voicemail
        record=True,
        # Limit call length as a safety valve
        time_limit=300,
    )
    return call.sid


async def dial_one(lead: dict, dry_run: bool, sem: asyncio.Semaphore):
    async with sem:
        ok, reason = compliance_gate(lead)
        if not ok:
            print(f"[SKIP] {lead['lead_id']} ({lead.get('phone')}): {reason}")
            return
        if dry_run:
            print(f"[DRY ] {lead['lead_id']} ({lead.get('phone')}): would dial")
            return
        try:
            sid = await asyncio.to_thread(place_call, lead)
            print(f"[DIAL] {lead['lead_id']} ({lead.get('phone')}): {sid}")
        except Exception as e:
            print(f"[ERR ] {lead['lead_id']}: {e}", file=sys.stderr)
        # Pace calls — carriers flag burst dialing as spam.
        await asyncio.sleep(2)


async def run(leads_csv: Path, dry_run: bool, max_concurrent: int):
    with leads_csv.open() as f:
        leads = list(csv.DictReader(f))

    sem = asyncio.Semaphore(max_concurrent)
    await asyncio.gather(*(dial_one(l, dry_run, sem) for l in leads))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("leads_csv", type=Path, help="Path to leads.csv")
    p.add_argument("--dry-run", action="store_true",
                   help="Run compliance gate but don't actually dial")
    p.add_argument("--max-concurrent", type=int, default=5,
                   help="Max simultaneous calls (default 5)")
    args = p.parse_args()
    asyncio.run(run(args.leads_csv, args.dry_run, args.max_concurrent))


if __name__ == "__main__":
    main()
