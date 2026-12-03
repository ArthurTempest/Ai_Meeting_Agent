"""
Vexa API client wrapper.

Handles all communication with the Vexa REST API and WebSocket endpoints
for dispatching bots, polling status, and fetching transcripts.

Vexa uses two separate API keys:
  - Bot key   (VEXA_BOT_KEY / vxa_bot_...) → joining & managing bots
  - TX key    (VEXA_TX_KEY  / vxa_tx_...)  → fetching transcripts
"""

import os
import json
import time
import requests
import websocket
from dotenv import load_dotenv

load_dotenv()


class VexaAPIClient:
    """Thin wrapper around the Vexa REST + WebSocket API."""

    def __init__(
        self,
        bot_key: str | None = None,
        tx_key: str | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
    ):
        # Vexa uses separate keys: one for bots (joining) and one for transcripts.
        # Falls back to a single VEXA_API_KEY if the split keys aren't provided.
        fallback = api_key or os.getenv("VEXA_API_KEY", "")
        self.bot_key = bot_key or os.getenv("VEXA_BOT_KEY", "") or fallback
        self.tx_key = tx_key or os.getenv("VEXA_TX_KEY", "") or fallback
        self.base_url = (base_url or os.getenv("VEXA_API_BASE", "https://api.cloud.vexa.ai")).rstrip("/")
        self.ws_url = os.getenv("VEXA_WS_URL", "wss://api.cloud.vexa.ai/ws")

        if not self.bot_key:
            raise ValueError(
                "VEXA_BOT_KEY (or VEXA_API_KEY) is required. Set it in .env or pass it to VexaAPIClient()."
            )

        self._bot_headers = {
            "X-API-Key": self.bot_key,
            "Content-Type": "application/json",
        }
        self._tx_headers = {
            "X-API-Key": self.tx_key or self.bot_key,
            "Content-Type": "application/json",
        }

    # ── Bot Management ──────────────────────────────────────────────

    def send_bot(
        self,
        platform: str,
        native_meeting_id: str,
        bot_name: str = "Meeting Assistant",
        language: str | None = None,
        task: str = "transcribe",
    ) -> dict:
        """
        Dispatch a Vexa bot into a meeting.

        Args:
            platform: One of 'google_meet', 'zoom', 'teams'.
            native_meeting_id: The meeting code from the URL
                               (e.g. 'abc-defg-hij' for meet.google.com/abc-defg-hij).
            bot_name: Display name shown inside the meeting.
            language: ISO language code (e.g. 'en', 'es'). None = auto-detect.
            task: 'transcribe' or 'translate'.

        Returns:
            JSON response from the API.
        """
        payload: dict = {
            "platform": platform,
            "native_meeting_id": native_meeting_id,
            "bot_name": bot_name,
            "task": task,
        }
        if language:
            payload["language"] = language

        resp = requests.post(
            f"{self.base_url}/bots",
            headers=self._bot_headers,
            json=payload,
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json()

    def get_bot_status(self) -> dict:
        """List all currently active bots (raw API response)."""
        resp = requests.get(
            f"{self.base_url}/bots/status",
            headers=self._bot_headers,
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()

    def get_running_bots(self) -> list[dict]:
        """Return the list of currently running bot dicts."""
        status = self.get_bot_status()
        if isinstance(status, list):
            return status
        return (
            status.get("running_bots")
            or status.get("running")
            or status.get("bots")
            or []
        )

    def remove_bot(self, platform: str, native_meeting_id: str) -> dict:
        """Force-remove a bot from a meeting."""
        resp = requests.delete(
            f"{self.base_url}/bots/{platform}/{native_meeting_id}",
            headers=self._bot_headers,
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()

    # ── Transcripts ─────────────────────────────────────────────────

    def get_transcript(self, platform: str, native_meeting_id: str) -> dict:
        """Fetch the full transcript for a completed (or live) meeting."""
        resp = requests.get(
            f"{self.base_url}/transcripts/{platform}/{native_meeting_id}",
            headers=self._tx_headers,
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json()

    # ── Meetings & Recordings ───────────────────────────────────────

    def list_meetings(self) -> dict:
        """List past meetings."""
        resp = requests.get(
            f"{self.base_url}/meetings",
            headers=self._tx_headers,
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()

    def get_meeting(self, platform: str, native_meeting_id: str) -> dict | None:
        """Return the latest meeting record for (platform, native_meeting_id)."""
        data = self.list_meetings()
        meetings = data if isinstance(data, list) else data.get("meetings", [])
        matches = [
            m for m in meetings
            if m.get("platform") == platform and m.get("native_meeting_id") == native_meeting_id
        ]
        if not matches:
            return None
        matches.sort(key=lambda m: m.get("id", 0), reverse=True)
        return matches[0]

    def wait_for_meeting(
        self,
        platform: str,
        native_meeting_id: str,
        poll_interval: int = 15,
        on_tick: callable | None = None,
    ) -> dict | None:
        """
        Poll until the meeting reaches a terminal state ('completed' or 'failed')
        and the bot has left.

        Returns the final meeting dict (or None if unavailable).
        """
        terminal_statuses = {"completed", "failed", "stopped", "error"}
        seen_running = False

        while True:
            time.sleep(poll_interval)
            running_bots = self.get_running_bots()
            bot_active = any(
                b.get("native_meeting_id") == native_meeting_id
                or b.get("meeting_id") == native_meeting_id
                for b in running_bots
            )
            if bot_active:
                seen_running = True

            meeting = self.get_meeting(platform, native_meeting_id)
            meeting_status = (meeting or {}).get("status", "").lower()

            if on_tick:
                on_tick(meeting_status or ("running" if bot_active else "pending"), bot_active)

            if meeting_status in terminal_statuses and not bot_active:
                return meeting

            if seen_running and not bot_active and meeting is None:
                return None

    def list_recordings(self) -> dict:
        """List stored audio recordings."""
        resp = requests.get(
            f"{self.base_url}/recordings",
            headers=self._tx_headers,
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()

    # ── Webhook Configuration ───────────────────────────────────────

    def configure_webhook(
        self,
        webhook_url: str,
        webhook_secret: str,
        events: dict | None = None,
    ) -> dict:
        """
        Register / update your webhook endpoint with Vexa.

        Args:
            webhook_url: The publicly reachable URL that Vexa will POST to.
            webhook_secret: Shared secret used to sign payloads (HMAC).
            events: Dict of event flags, e.g.
                    {"meeting.started": True, "meeting.completed": True}
        """
        if events is None:
            events = {
                "meeting.started": True,
                "meeting.completed": True,
                "bot.failed": True,
            }

        payload = {
            "webhook_url": webhook_url,
            "webhook_secret": webhook_secret,
            "webhook_events": events,
        }
        resp = requests.put(
            f"{self.base_url}/user/webhook",
            headers=self._bot_headers,
            json=payload,
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()

    # ── WebSocket Streaming ─────────────────────────────────────────

    def stream_transcript(
        self,
        platform: str,
        native_meeting_id: str,
        on_segment: callable | None = None,
        on_close: callable | None = None,
    ):
        """
        Open a WebSocket connection and stream live transcript segments.

        Args:
            platform: 'google_meet', 'zoom', etc.
            native_meeting_id: Meeting code.
            on_segment: Callback(segment_dict) for each transcript frame.
            on_close: Callback() when the socket closes.
        """
        ws_url = f"{self.ws_url}?api_key={self.tx_key}"

        def _on_open(ws):
            subscribe_msg = json.dumps({
                "action": "subscribe",
                "meetings": [
                    {"platform": platform, "native_id": native_meeting_id}
                ],
            })
            ws.send(subscribe_msg)

        def _on_message(ws, message):
            data = json.loads(message)
            msg_type = data.get("type", "")
            if msg_type in ("pong", "subscribed", "unsubscribed"):
                return
            if msg_type == "error":
                print(f"[WebSocket Error] {data.get('message') or data}")
                return

            payload = data.get("payload") if isinstance(data.get("payload"), dict) else data
            segments = payload.get("segments")
            if isinstance(segments, list):
                is_final = msg_type in ("transcript.finalized", "transcript.confirmed", "")
                for seg in segments:
                    if isinstance(seg, dict):
                        if "completed" not in seg and msg_type:
                            seg["completed"] = is_final
                        if on_segment:
                            on_segment(seg)
            elif "text" in payload and on_segment:
                on_segment(payload)

        def _on_close(ws, close_status_code, close_msg):
            if on_close:
                on_close()

        def _on_error(ws, error):
            print(f"[WebSocket Error] {error}")

        ws = websocket.WebSocketApp(
            ws_url,
            on_open=_on_open,
            on_message=_on_message,
            on_close=_on_close,
            on_error=_on_error,
        )
        ws.run_forever(ping_interval=30, ping_timeout=10)
