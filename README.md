# 🎙️ AI Meeting Agent (Vexa)

A Python agent that joins your **Google Meet** calls, transcribes the entire meeting, and saves the transcript when the call ends — powered by the [Vexa API](https://github.com/vexa-ai/vexa).

---

## Features

| Feature | Description |
|---|---|
| **One-command join** | Send a bot into any Google Meet with just the meeting code |
| **Auto-transcription** | Speaker-attributed, timestamped transcription with 100+ language support |
| **Wait & save** | Polls until the meeting ends, then auto-saves the transcript |
| **Live streaming** | Real-time WebSocket transcript feed during the meeting |
| **Webhook server** | Flask server that auto-saves transcripts on `meeting.completed` events |
| **Multi-format output** | Saves transcripts as `.txt`, `.md`, and `.json` |

---

## Quick Start

### 1. Install dependencies

```bash
cd "Ai Meeting Agent"
pip install -r requirements.txt
```

### 2. Configure your API key

```bash
copy .env.example .env
```

Open `.env` and set your **Vexa API key**:

```
VEXA_API_KEY=your_actual_api_key_here
```

> **Get a free API key** at [vexa.ai](https://vexa.ai) (sign in with Google).

### 3. Run

#### Interactive mode (easiest)

```bash
python run.py
```

#### CLI mode

```bash
# Send a bot into a meeting and wait for the transcript
python meeting_agent.py join https://meet.google.com/abc-defg-hij --wait

# Just dispatch the bot (don't wait)
python meeting_agent.py join abc-defg-hij

# Fetch a transcript for a past meeting
python meeting_agent.py transcript abc-defg-hij

# Stream the live transcript via WebSocket
python meeting_agent.py live abc-defg-hij

# Check active bots
python meeting_agent.py status

# Remove a bot from a meeting
python meeting_agent.py leave abc-defg-hij
```

---

## Usage Modes

### Mode 1: Join & Wait (simplest)

```bash
python meeting_agent.py join abc-defg-hij --wait
```

1. Bot joins the Google Meet
2. Agent polls every 30 s until the meeting ends
3. Automatically fetches & saves the full transcript to `./transcripts/`

### Mode 2: Live WebSocket Stream

```bash
python meeting_agent.py live abc-defg-hij
```

Watch the transcript appear in real time as people speak. When you press `Ctrl+C` or the WebSocket closes, the captured segments are saved.

### Mode 3: Webhook Server (for automation)

```bash
python meeting_agent.py webhook-server --port 5000
```

Runs a Flask server that listens for Vexa webhook events. When a meeting completes, it automatically fetches and saves the transcript.

> You'll need to expose this endpoint publicly (e.g. via [ngrok](https://ngrok.com)) and register it with Vexa:
>
> ```bash
> curl -X PUT "https://api.cloud.vexa.ai/user/webhook" \
>   -H "X-API-Key: $API_KEY" \
>   -H "Content-Type: application/json" \
>   -d '{
>     "webhook_url": "https://your-ngrok-url.ngrok.io/webhook/vexa",
>     "webhook_secret": "your_secret",
>     "webhook_events": {"meeting.completed": true}
>   }'
> ```

---

## Project Structure

```
Ai Meeting Agent/
├── meeting_agent.py        # CLI entry point (all commands)
├── run.py                  # Interactive menu-driven interface
├── vexa_client.py          # Vexa API client (REST + WebSocket)
├── transcript_formatter.py # Transcript → txt / md / json converter
├── requirements.txt        # Python dependencies
├── .env.example            # Configuration template
├── .gitignore
└── transcripts/            # Output directory (auto-created)
    ├── transcript_abc-defg-hij_20261120_120000.txt
    ├── transcript_abc-defg-hij_20261120_120000.md
    └── transcript_abc-defg-hij_20261120_120000.json
```

---

## Transcript Output Example

**Text format** (`transcript_*.txt`):

```
[00:00:12] Jane Doe:
  Let's lock down the API integration timeline by Friday.

[00:00:18] John Smith:
  Agreed. I'll draft the milestones tonight.
```

**Markdown format** (`transcript_*.md`):

```markdown
# Meeting Transcript
**Meeting ID:** `abc-defg-hij`
**Generated:** 2026-11-20 12:00:00

---
### 🗣️ Jane Doe
- `00:00:12` Let's lock down the API integration timeline by Friday.

### 🗣️ John Smith
- `00:00:18` Agreed. I'll draft the milestones tonight.
```

---

## Important Notes

- **Lobby admission**: The bot joins as a regular participant. If the meeting has a lobby/waiting room, someone must admit it.
- **Bot name**: Customise via `BOT_NAME` in `.env` or `--bot-name` flag.
- **Language**: Auto-detected by default. Force a language with `--language en`.
- **No browser extensions or Google Workspace admin** access required.

---

## License

This project uses the [Vexa](https://github.com/vexa-ai/vexa) open-source API (Apache 2.0).
