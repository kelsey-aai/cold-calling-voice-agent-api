"""
Bridge between Twilio Media Streams and the AssemblyAI Voice Agent API.

For each outbound call:
- Twilio hits /twilio/voice with the lead_id in the query string.
- We return TwiML that opens a Media Stream to /media-stream.
- /media-stream opens a Voice Agent API WebSocket, pumps mulaw both ways,
  and dispatches tool calls.
"""

import asyncio
import base64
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
ELEVENLABS_VOICE_ID = os.environ.get("ELEVENLABS_VOICE_ID", "EXAVITQu4vr4xnSDxMaL")
VOICE_AGENT_WS_URL = "wss://streaming.assemblyai.com/voice-agent/v1/ws"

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

    config = {
        "type": "session.start",
        "system_prompt": SYSTEM_PROMPT.format(
            lead_id=lead_id,
            phone=lead.get("phone", ""),
            first_name=lead.get("first_name", ""),
            prospect_name=lead.get("prospect_name", ""),
            prospect_title=lead.get("prospect_title", ""),
            prospect_company=lead.get("prospect_company", ""),
        ),
        "tools": TOOLS,
        "voice": {"provider": "elevenlabs", "voice_id": ELEVENLABS_VOICE_ID},
        "language": "en",
        "input_audio_format":  {"encoding": "pcm_mulaw", "sample_rate": 8000},
        "output_audio_format": {"encoding": "pcm_mulaw", "sample_rate": 8000},
    }

    async with websockets.connect(
        VOICE_AGENT_WS_URL,
        extra_headers={"Authorization": ASSEMBLYAI_API_KEY},
    ) as va_ws:
        await va_ws.send(json.dumps(config))

        async def pump_twilio_to_va():
            try:
                async for raw in twilio_ws.iter_text():
                    event = json.loads(raw)
                    kind = event.get("event")
                    if kind == "start":
                        stream_sid["value"] = event["start"]["streamSid"]
                    elif kind == "media":
                        await va_ws.send(json.dumps({
                            "type": "audio.input",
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

                if kind == "audio.output" and stream_sid["value"]:
                    await twilio_ws.send_text(json.dumps({
                        "event": "media",
                        "streamSid": stream_sid["value"],
                        "media": {"payload": event["audio"]},
                    }))

                elif kind == "tool.call":
                    result = dispatch_tool(event["name"], event.get("arguments", {}))
                    await va_ws.send(json.dumps({
                        "type": "tool.result",
                        "tool_call_id": event["tool_call_id"],
                        "content": result,
                    }))

                elif kind == "transcript.user.final":
                    print(f"[{lead_id}] User:  {event['text']}")

                elif kind == "transcript.agent.final":
                    print(f"[{lead_id}] Agent: {event['text']}")

                elif kind == "session.ended":
                    return

        await asyncio.gather(pump_twilio_to_va(), pump_va_to_twilio())
