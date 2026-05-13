# AI cold-calling agent on the Voice Agent API

A runnable outbound AI cold-calling agent built on AssemblyAI's Voice Agent API for the conversation, Twilio for the outbound dial, and a compliance layer that respects TCPA and DNC. Pulls leads from a CSV, scrubs them, dials, runs each conversation through one Voice Agent API WebSocket, books meetings via tool calls, and honors do-not-call requests immediately.

**Stack**

- **Conversation:** AssemblyAI Voice Agent API (one WebSocket = STT + LLM + TTS + turn detection + tool calling)
- **Telephony (outbound):** Twilio Voice + Media Streams
- **Compliance:** internal suppression list, federal DNC stub (integrate a real provider in production), TCPA time-window enforcement
- **Server:** FastAPI + WebSockets

> **Important:** This is a starter. Before you dial real numbers, integrate a real federal DNC provider, consult legal counsel on TCPA, state consent (CA, FL, PA, WA, IL, MD, MT, NH require two-party consent / AI disclosure), and GDPR for EU numbers. Update `compliance.py` accordingly.

---

## Architecture

```
  leads.csv
     │
     ▼
  dialer.py
     │  compliance_gate() ← TCPA / DNC / state / time-window
     ▼
  Twilio outbound dial (machine_detection enabled)
     │  TwiML → open Media Stream
     ▼
  bridge_server.py  /media-stream
     │  pumps Twilio mulaw ↔ Voice Agent API mulaw
     ▼
  AssemblyAI Voice Agent API
     │  audio in ─► STT ─► LLM(sales prompt + tools) ─► TTS ─► audio out
     │
     │  tool calls
     ▼
  Tool dispatcher
   - book_meeting
   - log_disposition
   - honor_dnc          ← highest-priority
   - mark_callback
```

The Voice Agent API runs the conversation. Your code runs the dialer, the compliance gate, the bridge, and the tools.

---

## Quickstart

### 1. Install

```bash
pip install -r requirements.txt
```

### 2. Configure

```bash
cp .env.example .env
```

You need:

- `ASSEMBLYAI_API_KEY` — [get one](https://www.assemblyai.com/dashboard/signup)
- `TWILIO_SID`, `TWILIO_TOKEN`, `TWILIO_FROM` — outbound-capable Twilio number
- `PUBLIC_URL` — your ngrok URL or production host
- `ELEVENLABS_VOICE_ID` — optional

### 3. Run the bridge

```bash
uvicorn bridge_server:app --port 8000
ngrok http 8000  # in a second terminal
```

Set `PUBLIC_URL` in `.env` to your ngrok URL.

### 4. Run a dry-run

```bash
python dialer.py --dry-run leads.csv
```

This runs the compliance gate against every lead without dialing. Fix anything that fails.

### 5. Dial for real (after legal review)

```bash
python dialer.py leads.csv --max-concurrent 5
```

---

## Files

| File | Purpose |
|---|---|
| `dialer.py` | Reads leads.csv, runs compliance gate, places outbound Twilio calls with concurrency control. |
| `bridge_server.py` | FastAPI app with `/twilio/voice` (TwiML) and `/media-stream` (Twilio ↔ Voice Agent API bridge). |
| `compliance.py` | TCPA time windows, internal DNC suppression, state two-party consent flags, federal DNC stub. |
| `tools.py` | Tool schemas + dispatcher (`book_meeting`, `log_disposition`, `honor_dnc`, `mark_callback`). |
| `prompts.py` | Sales system prompt with disclosure, opener, discovery, pitch, objection map, DNC rules. |
| `leads.csv` | Sample leads with required fields. |
| `suppression.txt` | Local DNC list (phone numbers, one per line). |
| `requirements.txt` | Python deps. |
| `.env.example` | Required env vars. |

---

## Compliance: the part most teams underweight

Three TCPA defaults built into this repo. Audit them, harden them, integrate real providers before production:

1. **Federal DNC scrub.** `compliance.on_federal_dnc()` is a stub. Integrate a real provider (DNC.gov programmatic feed, or a third-party like NumberShield) — it's a legal requirement.
2. **TCPA time windows.** No calls before 8am or after 9pm in the recipient's **local** time. The `timezone` column in `leads.csv` is required.
3. **Two-party consent disclosure.** In CA, FL, PA, WA, IL, MD, MT, NH (and others — verify with counsel), the agent must open with: "This call is being recorded, and you're speaking with an AI assistant." Built into `prompts.py`. Don't remove it.

If any check fails, the call is logged as `skipped` and never dialed.

**DNC honoring is the highest-priority tool call.** If the prospect says anything like "take me off your list" or "don't call me again," the agent calls `honor_dnc` immediately, acknowledges, and ends the call. No upselling. No "one more question." TCPA violations on DNC requests run $500–$1,500 per call.

---

## Cost

- **Voice Agent API:** $4.50/hr flat (STT + LLM + TTS + turn + tools)
- **Twilio outbound voice:** ~$0.014/min (varies by country)
- **Typical 90-second call:** ~$0.12–$0.18 all-in
- **Per-conversation cost (after 30–50% connect rate):** ~$0.30

Compare against a fully-loaded SDR at $70–100/hr and the unit economics generally favor the agent for high-volume top-of-funnel motions.

---

## Measuring success

Three numbers to track:

| Metric | Healthy range |
|---|---|
| Connection rate (% calls reaching a live human) | 30–50% with local-presence dialer |
| Conversation rate (% connects lasting >30s) | 25–40% |
| Book rate (% conversations ending in a meeting) | 5–15% warm, 1–3% cold |

**Read every transcript for the first 500 calls.** Most prompt failures and silently wrong transcriptions don't show up in the audio.

---

## License

MIT.
