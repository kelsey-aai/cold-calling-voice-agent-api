"""
Bridge between Twilio Media Streams and the AssemblyAI Voice Agent API.

For each outbound call:
- Twilio hits /twilio/voice with the lead_id in the query string.
- We return TwiML that opens a Media Stream to /media-stream.
- /media-stream opens a Voice Agent API WebSocket, pumps mulaw both ways,
  and dispatches tool calls.

API surface: https://www.assemblyai.com/docs/voice-agents/voice-agent-api/events-reference
Audio format: https://www.assemblyai.com/docs/voice-agents/voice-agent-api/audio-format
"""

import asyncio
import json
import os
from pathlib import Path

import websockets
from dotenv import load_dotenv
from fastapi import FastAPI, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response

from prompts import SYSTEM_PROMPT
from tools import TOOLS, dispatch_tool

load_dotenv()

ASSEMBLYAI_API_KEY = os.environ["ASSEMBLYAI_API_KEY"]
VOICE_AGENT_VOICE = os.environ.get("VOICE_AGENT_VOICE", "ivy")
VOICE_AGENT_WS_URL = "wss://agents.assemblyai.com/v1/ws"

LEAD_CACHE: dict[str, dict] = {}


def load_leads():
    import csv
    leads_csv = Path(__file__).parent / "leads.csv"
    with leads_csv.open() as f:
        for row in csv.DictReader(f):
            LEAD_CACHE[row["lead_id"]] = row


load_leads()
app = FastAPI()


@app.post("/twilio/voice")
async def twilio_voice(request: Request, lead_id: str = Query(...)):
    host = request.url.hostname
    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Connect>
    <Stream url="wss://{host}/media-stream?lead_id={lead_id}" />
  </Connect>
</Response>"""
    return Response(content=twiml, media_type="application/xml")


@app.websocket("/media-stream")
async def media_stream(twilio_ws: WebSocket, lead_id: str = Query(...)):
    await twilio_ws.accept()
    lead = LEAD_CACHE.get(lead_id, {"lead_id": lead_id})
    stream_sid = {"value": None}

    session_config = {
        "type": "session.update",
        "session": {
            "system_prompt": SYSTEM_PROMPT.format(
                lead_id=lead_id,
                phone=lead.get("phone", ""),
                first_name=lead.get("first_name", ""),
                prospect_name=lead.get("prospect_name", ""),
                prospect_title=lead.get("prospect_title", ""),
                prospect_company=lead.get("prospect_company", ""),
            ),
            "tools": TOOLS,
            # Telephony audio: G.711 μ-law at 8kHz on both ends.
            # Twilio sends base64 mulaw; AAI accepts it directly.
            "input": {"format": {"encoding": "audio/pcmu"}},
            "output": {
                "voice": VOICE_AGENT_VOICE,
                "format": {"encoding": "audio/pcmu"},
            },
        },
    }

    async with websockets.connect(
        VOICE_AGENT_WS_URL,
        additional_headers={"Authorization": f"Bearer {ASSEMBLYAI_API_KEY}"},
    ) as va_ws:
        await va_ws.send(json.dumps(session_config))

        ready = asyncio.Event()
        pending_tools: list[dict] = []

        async def pump_twilio_to_va():
            try:
                async for raw in twilio_ws.iter_text():
                    event = json.loads(raw)
                    kind = event.get("event")
                    if kind == "start":
                        stream_sid["value"] = event["start"]["streamSid"]
                    elif kind == "media":
                        if not ready.is_set():
                            continue  # Drop frames until session.ready
                        # Twilio's media payload is already base64 mulaw —
                        # pass straight through.
                        await va_ws.send(json.dumps({
                            "type": "input.audio",
                            "audio": event["media"]["payload"],
                        }))
                    elif kind == "stop":
                        return
            except WebSocketDisconnect:
                pass

        async def pump_va_to_twilio():
            async for raw in va_ws:
                event = json.loads(raw)
                kind = event.get("type")

                if kind == "session.ready":
                    ready.set()
                    print(f"[{lead_id}] Session ready: {event.get('session_id')}")

                elif kind == "reply.audio" and stream_sid["value"]:
                    # AAI sends base64 mulaw in `data`; Twilio expects base64
                    # mulaw in `media.payload`. Pass through.
                    await twilio_ws.send_text(json.dumps({
                        "event": "media",
                        "streamSid": stream_sid["value"],
                        "media": {"payload": event["data"]},
                    }))

                elif kind == "tool.call":
                    # Accumulate — flush on reply.done.
                    result = dispatch_tool(
                        event["name"], event.get("arguments", {})
                    )
                    pending_tools.append({
                        "call_id": event["call_id"],
                        "result": result,
                    })

                elif kind == "reply.done":
                    if event.get("status") == "interrupted":
                        pending_tools.clear()
                    elif pending_tools:
                        for tool in pending_tools:
                            value = tool["result"]
                            if not isinstance(value, str):
                                value = json.dumps(value)
                            await va_ws.send(json.dumps({
                                "type": "tool.result",
                                "call_id": tool["call_id"],
                                "result": value,
                            }))
                        pending_tools.clear()

                elif kind == "transcript.user":
                    print(f"[{lead_id}] User:  {event['text']}")

                elif kind == "transcript.agent":
                    print(f"[{lead_id}] Agent: {event['text']}")

                elif kind == "session.error":
                    print(
                        f"[{lead_id}] Session error "
                        f"[{event.get('code')}]: {event.get('message')}"
                    )

        await asyncio.gather(pump_twilio_to_va(), pump_va_to_twilio())
