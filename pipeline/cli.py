"""Local CLI for the same workspace operations exposed by FastAPI."""
from __future__ import annotations

import argparse
import json
import signal
import sys
from threading import Event

from pipeline.service import PipelineService


def main(argv=None):
    parser = argparse.ArgumentParser(description="Novel Pipeline — Qt-free local processing")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="One story file → one MP4 in the library")
    run.add_argument("path", help="One TXT file or one ZIP archive")
    run.add_argument("--title", required=True, help="Story title; names the library folder and session")
    run.add_argument("--thumbnail", required=True, help="Thumbnail background image")
    run.add_argument("--cover", required=True, help="Square page image for the video")
    run.add_argument("--qr", required=True, help="QR image for the video")
    run.add_argument("--confirm-gaps", action="store_true",
                     help="Accept numbering gaps (split by chapter numbers) after reviewing them")
    action = commands.add_parser("action", help="Continue a saved workspace using an API action")
    action.add_argument("action", help="Action name: prepare, tts, video, upload, edit, export, …")
    action.add_argument("--session", help="Saved session ID; omitted for a new workspace")
    action.add_argument("--options", default="{}", help="JSON options object (same shape as POST /api/jobs)")
    commands.add_parser("sessions", help="List saved work sessions")
    args = parser.parse_args(argv)
    service = PipelineService()
    if args.command == "sessions":
        print(json.dumps(service.sessions.list_sessions(), ensure_ascii=False, indent=2))
        return 0
    cancelled = Event()
    previous_handler = signal.signal(signal.SIGINT, lambda *_: cancelled.set())

    def progress(done, total, message):
        print(f"[{done}/{total}] {message}", file=sys.stderr, flush=True)

    results = []

    def perform(name, options):
        result = service.perform(name, options, cancel_event=cancelled, progress=progress)
        results.append({"action": name, **result})
        return not result.get("cancelled") and result.get("status") not in {"partial", "failed", "tts_incomplete"}

    try:
        if args.command == "action":
            if args.session:
                service.open_session(args.session)
            options = json.loads(args.options)
            if not isinstance(options, dict):
                raise ValueError("--options must be a JSON object.")
            success = perform(args.action, options)
        else:
            success = perform("load", {"path": args.path})
            if success:
                chapters = results[-1].get("chapters") or {}
                if chapters.get("requires_confirmation") and not args.confirm_gaps:
                    raise ValueError(f"Chapter numbering has gaps ({chapters.get('gap_detail') or 'see warnings'}). "
                                     "Review them, then rerun with --confirm-gaps.")
                options = {"title": args.title, "thumbnail_image": args.thumbnail,
                           "cover_image": args.cover, "qr_image": args.qr}
                if chapters.get("requires_confirmation"):
                    options["confirmation_fingerprint"] = chapters.get("fingerprint", "")
                success = perform("make_video", options)
        if service.document.original_input_text or service.document.chapter_groups:
            service.save_session()
        print(json.dumps({"session_id": service.session_id, "results": results}, ensure_ascii=False, indent=2))
        return 130 if cancelled.is_set() else (0 if success else 1)
    except Exception as error:
        if service.document.original_input_text or service.document.chapter_groups:
            try:
                service.save_session()
            except Exception as save_error:
                print(f"Could not save workspace: {save_error}", file=sys.stderr)
        print(str(error), file=sys.stderr)
        return 130 if cancelled.is_set() else 1
    finally:
        signal.signal(signal.SIGINT, previous_handler)


if __name__ == "__main__":
    raise SystemExit(main())
