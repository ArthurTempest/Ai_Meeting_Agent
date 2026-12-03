"""
Vexa AI Meeting Agent – Main entry point.

Usage:
    python meeting_agent.py join <meeting_url_or_code> [--bot-name NAME] [--language LANG]
    python meeting_agent.py join <meeting_url_or_code> --wait
    python meeting_agent.py transcript <meeting_url_or_code>
    python meeting_agent.py status
    python meeting_agent.py leave <meeting_url_or_code>
    python meeting_agent.py webhook-server [--port PORT]
"""

import argparse
import json
import os
import re
import sys
import time
import threading
from datetime import datetime

from dotenv import load_dotenv

load_dotenv()

from vexa_client import VexaAPIClient
from transcript_formatter import (
    format_transcript_text,
    format_transcript_markdown,
    save_transcript,
)

# ── Colour helpers (Windows-safe) ──────────────────────────────────
try:
    from colorama import init as colorama_init, Fore, Style
    colorama_init()
except ImportError:
    class _Noop:
        def __getattr__(self, _):
            return ""
    Fore = Style = _Noop()


def info(msg: str):
    print(f"{Fore.CYAN}[INFO]{Style.RESET_ALL}  {msg}")

def success(msg: str):
    print(f"{Fore.GREEN}[OK]{Style.RESET_ALL}    {msg}")

def warn(msg: str):
    print(f"{Fore.YELLOW}[WARN]{Style.RESET_ALL}  {msg}")

def error(msg: str):
    print(f"{Fore.RED}[ERROR]{Style.RESET_ALL} {msg}", file=sys.stderr)


# ── URL / meeting-code parsing ─────────────────────────────────────

PLATFORM_PATTERNS = {
    "google_meet": [
        re.compile(r"meet\.google\.com/([a-z\-]+)", re.I),
    ],
    "zoom": [
        re.compile(r"zoom\.us/j/(\d+)", re.I),
    ],
    "teams": [
        re.compile(r"teams\.microsoft\.com.+meetup-join/([^\s&]+)", re.I),
    ],
}


def parse_meeting_input(raw: str) -> tuple[str, str]:
    """
    Parse a meeting URL or bare code into (platform, native_meeting_id).

    Supports:
      - https://meet.google.com/abc-defg-hij  →  ('google_meet', 'abc-defg-hij')
      - abc-defg-hij                           →  ('google_meet', 'abc-defg-hij')
      - https://zoom.us/j/123456789            →  ('zoom', '123456789')
    """
    for platform, patterns in PLATFORM_PATTERNS.items():
        for pat in patterns:
            m = pat.search(raw)
            if m:
                return platform, m.group(1)

    # Fallback: treat bare input as a Google Meet code
    code = raw.strip().strip("/")
    if re.match(r"^[a-z]{3,4}-[a-z]{3,5}-[a-z]{3,4}$", code, re.I):
        return "google_meet", code

    error(f"Could not parse meeting platform/code from: {raw}")
    sys.exit(1)


# ── Commands ────────────────────────────────────────────────────────

def cmd_join(args):
    """Send a Vexa bot into the meeting and optionally wait for it to end."""
    client = VexaAPIClient()
    platform, meeting_id = parse_meeting_input(args.meeting)
    bot_name = args.bot_name or os.getenv("BOT_NAME", "Meeting Assistant")

    info(f"Dispatching bot '{bot_name}' to {platform} / {meeting_id} …")

    try:
        result = client.send_bot(
            platform=platform,
            native_meeting_id=meeting_id,
            bot_name=bot_name,
            language=args.language,
        )
        success(f"Bot dispatched!  API response: {json.dumps(result, indent=2)}")
    except Exception as exc:
        error(f"Failed to dispatch bot: {exc}")
        sys.exit(1)

    if not args.wait:
        info("Bot is running. Use 'transcript' command later to fetch the transcript.")
        info(f"Or re-run with --wait to poll until the meeting ends.")
        return

    # ── Wait / Poll mode ────────────────────────────────────────
    info("Waiting for meeting to finish (polling every 15 s) …")
    info("Press Ctrl+C to stop waiting (the bot stays in the meeting).\n")

    output_dir = os.getenv("TRANSCRIPT_OUTPUT_DIR", "./transcripts")

    def on_tick(status_label: str, bot_active: bool):
        state = "active" if bot_active else status_label
        info(f"Meeting status: {state}  ({datetime.now().strftime('%H:%M:%S')})")

    try:
        meeting = client.wait_for_meeting(
            platform=platform,
            native_meeting_id=meeting_id,
            poll_interval=15,
            on_tick=on_tick,
        )
        if meeting and meeting.get("status") == "failed":
            warn(f"Meeting ended with status 'failed' (stage={meeting.get('failure_stage')}, reason={meeting.get('completion_reason')}).")
        else:
            info("Bot has left the meeting — fetching final transcript …")
    except KeyboardInterrupt:
        warn("\nStopped waiting.  Bot is still in the meeting.")
        warn(f"Run:  python meeting_agent.py transcript {args.meeting}")
        return

    # Fetch & save the transcript
    _fetch_and_save(client, platform, meeting_id, output_dir)


def cmd_transcript(args):
    """Fetch and save the transcript for a meeting."""
    client = VexaAPIClient()
    platform, meeting_id = parse_meeting_input(args.meeting)
    output_dir = os.getenv("TRANSCRIPT_OUTPUT_DIR", "./transcripts")
    _fetch_and_save(client, platform, meeting_id, output_dir)


def cmd_status(args):
    """Show all active bots."""
    client = VexaAPIClient()
    info("Fetching active bot status …")
    try:
        status = client.get_bot_status()
        print(json.dumps(status, indent=2))
    except Exception as exc:
        error(f"Could not fetch status: {exc}")


def cmd_leave(args):
    """Force-remove the bot from a meeting."""
    client = VexaAPIClient()
    platform, meeting_id = parse_meeting_input(args.meeting)
    info(f"Removing bot from {platform} / {meeting_id} …")
    try:
        result = client.remove_bot(platform, meeting_id)
        success(f"Bot removed.  {json.dumps(result, indent=2)}")
    except Exception as exc:
        error(f"Failed to remove bot: {exc}")


def cmd_live(args):
    """Stream the live transcript via WebSocket."""
    client = VexaAPIClient()
    platform, meeting_id = parse_meeting_input(args.meeting)
    output_dir = os.getenv("TRANSCRIPT_OUTPUT_DIR", "./transcripts")

    info(f"Streaming live transcript for {platform} / {meeting_id} …")
    info("Press Ctrl+C to stop.\n")

    all_segments: list[dict] = []

    def on_segment(seg):
        speaker = seg.get("speaker", "???")
        text = seg.get("text", "")
        completed = seg.get("completed", True)
        marker = "" if completed else " (draft)"
        print(f"  {Fore.YELLOW}{speaker}{Style.RESET_ALL}: {text}{marker}")
        if completed:
            all_segments.append(seg)

    def on_close():
        info("WebSocket closed — saving transcript …")
        if all_segments:
            paths = save_transcript(all_segments, meeting_id, output_dir)
            for fmt, path in paths.items():
                success(f"  [{fmt}] {path}")
        else:
            warn("No completed segments were captured.")

    try:
        client.stream_transcript(
            platform=platform,
            native_meeting_id=meeting_id,
            on_segment=on_segment,
            on_close=on_close,
        )
    except KeyboardInterrupt:
        info("\nStopped streaming.")
        if all_segments:
            info("Saving captured segments …")
            paths = save_transcript(all_segments, meeting_id, output_dir)
            for fmt, path in paths.items():
                success(f"  [{fmt}] {path}")


def cmd_webhook_server(args):
    """
    Start a lightweight Flask webhook server that listens for
    Vexa meeting lifecycle events and auto-saves transcripts
    when meetings complete.
    """
    try:
        from flask import Flask, request as flask_request, jsonify
    except ImportError:
        error("Flask is required for the webhook server.  pip install flask")
        sys.exit(1)

    import hmac
    import hashlib

    app = Flask(__name__)
    client = VexaAPIClient()
    webhook_secret = os.getenv("WEBHOOK_SECRET", "change_me_to_a_random_secret")
    output_dir = os.getenv("TRANSCRIPT_OUTPUT_DIR", "./transcripts")

    def verify_signature(payload_body: bytes, signature: str) -> bool:
        expected = hmac.new(
            webhook_secret.encode(), payload_body, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(expected, signature)

    @app.route("/health", methods=["GET"])
    def health():
        return jsonify({"status": "ok"})

    @app.route("/webhook/vexa", methods=["POST"])
    def vexa_webhook():
        sig = flask_request.headers.get("X-Webhook-Signature", "")
        if webhook_secret != "change_me_to_a_random_secret":
            if not verify_signature(flask_request.data, sig):
                warn("Webhook signature verification FAILED — ignoring request.")
                return jsonify({"error": "bad signature"}), 403

        event = flask_request.json or {}
        event_type = event.get("event") or event.get("type", "unknown")
        info(f"Webhook received: {event_type}")

        if event_type == "meeting.completed":
            platform = event.get("platform", "google_meet")
            meeting_id = event.get("native_meeting_id", event.get("meeting_id", ""))
            if meeting_id:
                info(f"Meeting completed: {platform}/{meeting_id} — fetching transcript …")
                try:
                    _fetch_and_save(client, platform, meeting_id, output_dir)
                except Exception as exc:
                    error(f"Failed to fetch transcript: {exc}")
            else:
                warn("meeting.completed event had no meeting ID.")

        elif event_type == "meeting.started":
            info(f"Meeting started: {event}")

        elif event_type == "bot.failed":
            error(f"Bot failed: {event}")

        return jsonify({"received": True})

    port = int(args.port or os.getenv("WEBHOOK_PORT", 5000))
    info(f"Starting webhook server on port {port} …")
    info(f"Webhook URL:  http://<your-host>:{port}/webhook/vexa")
    app.run(host="0.0.0.0", port=port, debug=False)


# ── Shared helpers ──────────────────────────────────────────────────

def _fetch_and_save(client: VexaAPIClient, platform: str, meeting_id: str, output_dir: str):
    """Fetch the transcript and save it in all formats."""
    try:
        transcript_data = client.get_transcript(platform, meeting_id)
    except Exception as exc:
        error(f"Could not fetch transcript: {exc}")
        return

    if not transcript_data:
        warn("Transcript is empty.")
        return

    # Print a preview
    print()
    print(f"{Fore.CYAN}{'═' * 60}{Style.RESET_ALL}")
    print(format_transcript_text(transcript_data))
    print(f"{Fore.CYAN}{'═' * 60}{Style.RESET_ALL}")
    print()

    paths = save_transcript(transcript_data, meeting_id, output_dir)
    for fmt, path in paths.items():
        success(f"Saved [{fmt}]: {path}")


# ── CLI Argument Parser ────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="meeting_agent",
        description="Vexa AI Meeting Agent – Join meetings & get transcripts.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # join
    p_join = sub.add_parser("join", help="Send a bot into a meeting.")
    p_join.add_argument("meeting", help="Meeting URL or code (e.g. abc-defg-hij)")
    p_join.add_argument("--bot-name", default=None, help="Bot display name")
    p_join.add_argument("--language", default=None, help="ISO language code (auto-detect if omitted)")
    p_join.add_argument(
        "--wait", action="store_true",
        help="Wait for the meeting to end, then auto-save the transcript."
    )
    p_join.set_defaults(func=cmd_join)

    # transcript
    p_trans = sub.add_parser("transcript", help="Fetch & save a meeting transcript.")
    p_trans.add_argument("meeting", help="Meeting URL or code")
    p_trans.set_defaults(func=cmd_transcript)

    # status
    p_stat = sub.add_parser("status", help="Show active bots.")
    p_stat.set_defaults(func=cmd_status)

    # leave
    p_leave = sub.add_parser("leave", help="Remove a bot from a meeting.")
    p_leave.add_argument("meeting", help="Meeting URL or code")
    p_leave.set_defaults(func=cmd_leave)

    # live
    p_live = sub.add_parser("live", help="Stream live transcript via WebSocket.")
    p_live.add_argument("meeting", help="Meeting URL or code")
    p_live.set_defaults(func=cmd_live)

    # webhook-server
    p_wh = sub.add_parser("webhook-server", help="Start the webhook listener server.")
    p_wh.add_argument("--port", default=None, help="Port to listen on")
    p_wh.set_defaults(func=cmd_webhook_server)

    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()

    print()
    print(f"{Fore.CYAN}╔══════════════════════════════════════════╗{Style.RESET_ALL}")
    print(f"{Fore.CYAN}║   Vexa AI Meeting Agent                  ║{Style.RESET_ALL}")
    print(f"{Fore.CYAN}╚══════════════════════════════════════════╝{Style.RESET_ALL}")
    print()

    args.func(args)


if __name__ == "__main__":
    main()
