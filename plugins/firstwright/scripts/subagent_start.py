"""Consolidated SubagentStart hook: skill slots, project memory, taste, role addenda, and live tracker sync."""

from __future__ import annotations

import sys

import fwlib
import night_hook
import night_reviews
import slotlib
import slots
import test_gate
import tracker_sync


def main():
    try:
        payload = fwlib.read_input()
        role = fwlib.role_for(payload)
        if not role:
            return 0
        night_reviews.record(payload, "start")
        tracker_sync.on_subagent_start(payload)
        installed = slotlib.Installed(payload.get("transcript_path"))
        text = slots.build_context(role["name"], installed)
        if text:
            fwlib.emit_context("SubagentStart", text)
            sys.stdout.flush()
        with night_hook.deadline(20):  # a huge folder can take long
            test_gate.record(payload, "start")
    except Exception:  # noqa: BLE001, S110 - never crash SubagentStart
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
