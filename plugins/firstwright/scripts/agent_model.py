"""PreToolUse (Agent): give a firstwright agent the model and effort of the active fleet preset.

An agent that the preset does not name runs on the session model when the `model` option is
"session", else on its own. An agent set to another tool is started here only as the fallback:
it keeps its built-in Claude model, and the user is told. So is a mistake in fleet.conf that
concerns the agent.

The session model comes from the last main-session assistant `message.model` or
`model` attachment (`identity.modelId`) in the transcript, which follows `/model`
switches. Claude Code may not have written the transcript yet at the first Agent call
of a session, so the model recorded at SessionStart (`fwlib.session_model`) is the
fallback. When neither tells it, the input is left unchanged. Never sets a permission
decision.
"""

import json
import os

import fleet
import fwlib

ALIASES = ("opus", "sonnet", "haiku", "fable")
CHUNK = 1 << 16


def _lines_backwards(path):
    """Yield the file's lines from last to first without reading it all."""
    with open(path, "rb") as handle:
        handle.seek(0, os.SEEK_END)
        position = handle.tell()
        rest = b""
        while position > 0:
            step = min(CHUNK, position)
            position -= step
            handle.seek(position)
            block = handle.read(step) + rest
            lines = block.split(b"\n")
            rest = lines.pop(0)
            yield from reversed(lines)
        yield rest


def session_alias(transcript_path):
    """The alias of the last main-session assistant model, or None."""
    if not transcript_path:
        return None
    try:
        for raw in _lines_backwards(transcript_path):
            if b'"assistant"' not in raw and b'"model"' not in raw:
                continue
            try:
                record = json.loads(raw.decode("utf-8", errors="replace"))
            except ValueError:
                continue
            if not isinstance(record, dict) or record.get("isSidechain"):
                continue
            model = None
            if record.get("type") == "assistant":
                message = record.get("message")
                model = message.get("model") if isinstance(message, dict) else None
            elif record.get("type") == "attachment":
                # The first Agent call of a session can run before its assistant
                # message is written; the turn's model attachment is already there.
                attachment = record.get("attachment")
                if isinstance(attachment, dict) and attachment.get("type") == "model":
                    identity = attachment.get("identity")
                    model = identity.get("modelId") if isinstance(identity, dict) else None
            alias = alias_of(model)
            if alias:
                return alias
            # e.g. "<synthetic>": keep looking further back
    except OSError:
        return None
    return None


def alias_of(model):
    """The Agent-tool alias for a model id such as "claude-haiku-5-5", or None."""
    if not isinstance(model, str):
        return None
    lowered = model.lower()
    return next((alias for alias in ALIASES if alias in lowered), None)


def main():
    try:
        payload = fwlib.read_input()
        tool_input = payload.get("tool_input") if payload else None
        if not isinstance(tool_input, dict):
            return 0
        role = fwlib.agent_role(tool_input.get("subagent_type"))
        if role is None:
            return 0
        crew = fleet.load()
        changes, told = {}, fleet.messages(crew, role)
        if there := fleet.outside(crew, role):  # the fallback, for example after run_helper.py ended with 3
            runs_on = tool_input.get("model") or "its built-in model"
            told.append(
                f"firstwright: preset `{crew.preset}` sets the {fleet.names()[role]} to {there.provider},"
                f" but it runs in Claude now, on {runs_on}."
            )
        elif choice := crew.helpers.get(role):
            # What the main session passes itself wins over the preset, each on its own.
            given = {"model": choice.model, "effort": choice.effort}
            changes = {k: v for k, v in given.items() if v and not tool_input.get(k)}
        elif fwlib.option("model") == "session":
            changes = {"model": "session"}
        if changes.get("model") == "session":
            changes["model"] = session_alias(payload.get("transcript_path")) or alias_of(
                fwlib.session_model(payload.get("session_id"))
            )
            if not changes["model"]:
                del changes["model"]
        message = "\n".join(told)
        if changes:
            fwlib.emit_updated_input({**tool_input, **changes}, message)
        elif message:
            fwlib.emit({"systemMessage": message})
    except Exception:  # noqa: BLE001, S110 - model override must never crash Agent calls
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
