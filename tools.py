"""Tool definitions and dispatcher for the cold-calling agent.

In production, replace the stubs with real calls to:
- Your calendar / scheduling API for book_meeting
- Your CRM for log_disposition
- Your DNC database for honor_dnc
- Your scheduling backend for mark_callback
"""

import json

from compliance import add_to_suppression

TOOLS = [
    {
        "type": "function",
        "name": "book_meeting",
        "description": (
            "Book a meeting with the prospect on the rep's calendar. Call "
            "this when the prospect agrees to a specific time."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "lead_id": {"type": "string"},
                "preferred_time": {
                    "type": "string",
                    "description": "ISO 8601 or human-readable time the prospect agreed to.",
                },
                "email": {
                    "type": "string",
                    "description": "Prospect's confirmed email for the calendar invite.",
                },
            },
            "required": ["lead_id", "preferred_time", "email"],
        },
    },
    {
        "type": "function",
        "name": "log_disposition",
        "description": "Record the outcome of the call in the CRM.",
        "parameters": {
            "type": "object",
            "properties": {
                "lead_id": {"type": "string"},
                "disposition": {
                    "type": "string",
                    "enum": [
                        "booked",
                        "not_now",
                        "not_interested",
                        "wrong_person",
                        "left_voicemail",
                        "dnc",
                    ],
                },
                "notes": {"type": "string"},
            },
            "required": ["lead_id", "disposition"],
        },
    },
    {
        "type": "function",
        "name": "honor_dnc",
        "description": (
            "Add the prospect to the do-not-call list immediately. Call this "
            "the moment the prospect asks to be removed, says 'don't call "
            "me again,' or similar. Highest priority."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "lead_id": {"type": "string"},
                "phone": {"type": "string"},
            },
            "required": ["lead_id", "phone"],
        },
    },
    {
        "type": "function",
        "name": "mark_callback",
        "description": (
            "Schedule a callback at a time the prospect requests. Use when "
            "the prospect says 'call me back later' or 'email me first'."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "lead_id": {"type": "string"},
                "preferred_time": {"type": "string"},
                "notes": {"type": "string"},
            },
            "required": ["lead_id", "preferred_time"],
        },
    },
]


def dispatch_tool(name: str, arguments) -> str:
    args = arguments if isinstance(arguments, dict) else json.loads(arguments)

    if name == "book_meeting":
        # In production: hit your calendar API and send a confirmation email.
        print(f"[BOOK] {args['lead_id']} @ {args['preferred_time']} → {args['email']}")
        return (
            f"Booked for {args['preferred_time']}. Calendar invite sent to "
            f"{args['email']}."
        )

    if name == "log_disposition":
        # In production: update the lead record in the CRM.
        print(f"[DISPO] {args['lead_id']}: {args['disposition']} — {args.get('notes', '')}")
        return f"Logged disposition: {args['disposition']}."

    if name == "honor_dnc":
        # Immediately add to suppression — both for the current run and on disk.
        phone = args.get("phone", "")
        if phone:
            add_to_suppression(phone)
        print(f"[DNC] {args['lead_id']} ({phone}) added to suppression list")
        return "Added to do-not-call list. You will not be contacted again."

    if name == "mark_callback":
        print(
            f"[CALLBACK] {args['lead_id']} @ {args['preferred_time']} — "
            f"{args.get('notes', '')}"
        )
        return f"Callback scheduled for {args['preferred_time']}."

    return f"Unknown tool: {name}"
