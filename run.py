"""
Quick-start script – Interactive meeting agent session.

Run with:  python run.py
"""

import os
import sys
from dotenv import load_dotenv

load_dotenv()

from vexa_client import VexaAPIClient
from transcript_formatter import format_transcript_text, save_transcript

try:
    from colorama import init as colorama_init, Fore, Style
    colorama_init()
except ImportError:
    class _Noop:
        def __getattr__(self, _):
            return ""
    Fore = Style = _Noop()


BANNER = f"""
{Fore.CYAN}╔═══════════════════════════════════════════════════╗
║        Vexa AI  –  Meeting Transcript Agent       ║
╚═══════════════════════════════════════════════════╝{Style.RESET_ALL}
"""


def main():
    print(BANNER)

    bot_key = os.getenv("VEXA_BOT_KEY", "")
    tx_key = os.getenv("VEXA_TX_KEY", "")
    if not bot_key:
        print(f"{Fore.RED}ERROR:{Style.RESET_ALL} VEXA_BOT_KEY is not set.")
        print("  1. Copy .env.example → .env")
        print("  2. Add your Vexa keys (get them at https://vexa.ai/account)")
        sys.exit(1)

    client = VexaAPIClient(bot_key=bot_key, tx_key=tx_key)
    print(f"{Fore.GREEN}✓{Style.RESET_ALL} Connected to Vexa API at {client.base_url}")
    print(f"  Bot key: {bot_key[:12]}…  |  TX key: {tx_key[:12]}…\n")

    while True:
        print(f"{Fore.YELLOW}What would you like to do?{Style.RESET_ALL}")
        print("  [1] Join a Google Meet & wait for transcript")
        print("  [2] Join a Google Meet (no wait)")
        print("  [3] Fetch transcript for a past meeting")
        print("  [4] Stream live transcript (WebSocket)")
        print("  [5] Check active bots")
        print("  [6] Remove a bot from a meeting")
        print("  [0] Exit")
        print()
        choice = input(f"{Fore.CYAN}>{Style.RESET_ALL} ").strip()

        if choice == "0":
            print("Bye! 👋")
            break

        elif choice in ("1", "2"):
            url = input("Enter Google Meet URL or code (e.g. abc-defg-hij): ").strip()
            if not url:
                continue
            name = input(f"Bot name [{os.getenv('BOT_NAME', 'Meeting Assistant')}]: ").strip()
            if not name:
                name = os.getenv("BOT_NAME", "Meeting Assistant")

            # Parse the meeting code
            import re
            m = re.search(r"meet\.google\.com/([a-z\-]+)", url, re.I)
            meeting_id = m.group(1) if m else url.strip().strip("/")

            print(f"\n{Fore.CYAN}[INFO]{Style.RESET_ALL}  Sending bot '{name}' to google_meet / {meeting_id} …")
            try:
                result = client.send_bot(
                    platform="google_meet",
                    native_meeting_id=meeting_id,
                    bot_name=name,
                )
                print(f"{Fore.GREEN}[OK]{Style.RESET_ALL}    Bot dispatched!\n")
            except Exception as exc:
                print(f"{Fore.RED}[ERROR]{Style.RESET_ALL} {exc}\n")
                continue

            if choice == "1":
                from datetime import datetime
                print(f"{Fore.CYAN}[INFO]{Style.RESET_ALL}  Polling every 15 s until the meeting ends …")
                print("  Press Ctrl+C to stop waiting.\n")

                def on_tick(status_label: str, bot_active: bool):
                    state = "active" if bot_active else status_label
                    print(f"  … meeting {state} ({datetime.now().strftime('%H:%M:%S')})")

                try:
                    meeting = client.wait_for_meeting(
                        platform="google_meet",
                        native_meeting_id=meeting_id,
                        poll_interval=15,
                        on_tick=on_tick,
                    )
                    if meeting and meeting.get("status") == "failed":
                        print(f"\n{Fore.YELLOW}[WARN]{Style.RESET_ALL}  Meeting ended with status 'failed' (reason={meeting.get('completion_reason')}).")
                    else:
                        print(f"\n{Fore.GREEN}[OK]{Style.RESET_ALL}    Meeting ended!")
                except KeyboardInterrupt:
                    print(f"\n{Fore.YELLOW}[WARN]{Style.RESET_ALL}  Stopped waiting. Bot is still in the meeting.\n")
                    continue

                # Fetch transcript
                print(f"{Fore.CYAN}[INFO]{Style.RESET_ALL}  Fetching final transcript …\n")
                try:
                    transcript = client.get_transcript("google_meet", meeting_id)
                    print(format_transcript_text(transcript))
                    print()
                    output_dir = os.getenv("TRANSCRIPT_OUTPUT_DIR", "./transcripts")
                    paths = save_transcript(transcript, meeting_id, output_dir)
                    for fmt, path in paths.items():
                        print(f"{Fore.GREEN}[OK]{Style.RESET_ALL}    Saved [{fmt}]: {path}")
                except Exception as exc:
                    print(f"{Fore.RED}[ERROR]{Style.RESET_ALL} {exc}")
            print()

        elif choice == "3":
            url = input("Enter meeting URL or code: ").strip()
            if not url:
                continue
            import re
            m = re.search(r"meet\.google\.com/([a-z\-]+)", url, re.I)
            meeting_id = m.group(1) if m else url.strip().strip("/")
            try:
                transcript = client.get_transcript("google_meet", meeting_id)
                print()
                print(format_transcript_text(transcript))
                print()
                output_dir = os.getenv("TRANSCRIPT_OUTPUT_DIR", "./transcripts")
                paths = save_transcript(transcript, meeting_id, output_dir)
                for fmt, path in paths.items():
                    print(f"{Fore.GREEN}[OK]{Style.RESET_ALL}    Saved [{fmt}]: {path}")
            except Exception as exc:
                print(f"{Fore.RED}[ERROR]{Style.RESET_ALL} {exc}")
            print()

        elif choice == "4":
            url = input("Enter meeting URL or code: ").strip()
            if not url:
                continue
            import re
            m = re.search(r"meet\.google\.com/([a-z\-]+)", url, re.I)
            meeting_id = m.group(1) if m else url.strip().strip("/")

            segments = []

            def on_seg(seg):
                speaker = seg.get("speaker", "???")
                text = seg.get("text", "")
                done = seg.get("completed", True)
                tag = "" if done else " (draft)"
                print(f"  {Fore.YELLOW}{speaker}{Style.RESET_ALL}: {text}{tag}")
                if done:
                    segments.append(seg)

            def on_close():
                if segments:
                    output_dir = os.getenv("TRANSCRIPT_OUTPUT_DIR", "./transcripts")
                    paths = save_transcript(segments, meeting_id, output_dir)
                    for fmt, path in paths.items():
                        print(f"{Fore.GREEN}[OK]{Style.RESET_ALL}    Saved [{fmt}]: {path}")

            print(f"\n{Fore.CYAN}[INFO]{Style.RESET_ALL}  Streaming live transcript … (Ctrl+C to stop)\n")
            try:
                client.stream_transcript("google_meet", meeting_id, on_seg, on_close)
            except KeyboardInterrupt:
                print()
                if segments:
                    output_dir = os.getenv("TRANSCRIPT_OUTPUT_DIR", "./transcripts")
                    paths = save_transcript(segments, meeting_id, output_dir)
                    for fmt, path in paths.items():
                        print(f"{Fore.GREEN}[OK]{Style.RESET_ALL}    Saved [{fmt}]: {path}")
            print()

        elif choice == "5":
            try:
                status = client.get_bot_status()
                import json
                print(json.dumps(status, indent=2))
            except Exception as exc:
                print(f"{Fore.RED}[ERROR]{Style.RESET_ALL} {exc}")
            print()

        elif choice == "6":
            url = input("Enter meeting URL or code: ").strip()
            if not url:
                continue
            import re
            m = re.search(r"meet\.google\.com/([a-z\-]+)", url, re.I)
            meeting_id = m.group(1) if m else url.strip().strip("/")
            try:
                result = client.remove_bot("google_meet", meeting_id)
                print(f"{Fore.GREEN}[OK]{Style.RESET_ALL}    Bot removed.")
            except Exception as exc:
                print(f"{Fore.RED}[ERROR]{Style.RESET_ALL} {exc}")
            print()

        else:
            print("Invalid choice.\n")


if __name__ == "__main__":
    main()
