"""Protocol v1: one JSON object per line, UTF-8. The only encoder/decoder."""
import json

# add-on to helper ops (plan, protocol v1)
OPS = {"speak", "stop", "tone", "quit"}


# helper to add-on `error` codes. FATAL: the helper exits after sending one (the add-on treats
# any code it does not know as fatal too). The others keep the helper running.
FATAL_CODES = {"no_mic", "mic_busy", "model_missing", "low_memory", "bad_config",
               "no_speaker", "helper_crashed", "load_failed"}
NOT_FATAL_CODES = {"mic_silent", "stt_failed", "tts_failed"}


def encode(ev: str, **fields) -> str:
    """One line, no newline inside (json.dumps escapes newlines in strings)."""
    return json.dumps({"ev": ev, **fields}, ensure_ascii=False, separators=(",", ":"))


def decode(line: str) -> dict | None:
    """The object for a JSON object line with a known `op`; None for anything else."""
    try:
        obj = json.loads(line)
    except (ValueError, TypeError, RecursionError):
        return None
    if not isinstance(obj, dict) or not isinstance(obj.get("op"), str) or obj["op"] not in OPS:
        return None
    return obj
