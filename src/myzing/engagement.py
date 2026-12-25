"""Zing-owned durable delivery of observed Uoink engagement events.

The study result stays primary. Before Zing reports that it accepted a
verified kept-media handoff, this module either obtains an accounted Uoink
receipt or persists the exact event in Zing's workspace. Uncertain delivery
is ``spooled``; permanent rejection remains durably visible.
"""

from __future__ import annotations

import json
import os
import socket
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from myzing import storage, suite_peer, urls

_STATE_VERSION = 1
_MAX_RESPONSE_BYTES = 1024 * 1024
_TIMEOUT = 5.0
_LOCK = threading.RLock()
_TOP_KEYS = {"ok", "contract", "version", "data"}
_ERROR_TOP_KEYS = {"ok", "contract", "version", "error"}
_DATA_KEYS = {"submitted", "accepted", "duplicates", "rejected"}
_ERROR_KEYS = {"code", "message", "retryable"}
_EVENT_KEYS = {
    "event_id",
    "item_ref",
    "event_type",
    "source_product",
    "occurred_at",
}


class EngagementStorageError(RuntimeError):
    """The local durability boundary could not be read or committed."""


class _DeliveryError(RuntimeError):
    def __init__(self, code: str, message: str, *, retryable: bool):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(
        timespec="seconds").replace("+00:00", "Z")


def _state_path() -> Path:
    return storage.workspace_root() / "engagement.json"


def _empty_state() -> dict[str, Any]:
    return {
        "version": _STATE_VERSION,
        "pending": {},
        "receipts": {},
        "rejections": {},
    }


def _read_state() -> dict[str, Any]:
    path = _state_path()
    for attempt in range(50):
        try:
            raw = path.read_text(encoding="utf-8")
            break
        except FileNotFoundError:
            return _empty_state()
        except OSError as error:
            # Windows refuses a file that is being replaced this instant.
            if attempt == 49 or not isinstance(error, PermissionError):
                raise EngagementStorageError(
                    "Zing's engagement spool is unreadable") from error
            time.sleep(0.002)
    try:
        state = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise EngagementStorageError(
            "Zing's engagement spool is not valid JSON") from error
    if (
        not isinstance(state, dict)
        or set(state) != {
            "version", "pending", "receipts", "rejections"}
        or state.get("version") != _STATE_VERSION
        or not all(
            isinstance(state.get(key), dict)
            for key in ("pending", "receipts", "rejections")
        )
    ):
        raise EngagementStorageError(
            "Zing's engagement spool has an unsupported shape")
    return state


def _write_state(state: dict[str, Any]) -> None:
    path = _state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(
        prefix=".engagement-",
        suffix=".json",
        dir=path.parent,
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(
                state,
                stream,
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(50):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if attempt == 49:
                    raise
                time.sleep(0.002)
    except OSError as error:
        Path(temporary).unlink(missing_ok=True)
        raise EngagementStorageError(
            "Zing could not commit its engagement spool") from error


@contextmanager
def _spool() -> Iterator[dict[str, Any]]:
    """The spool, held against every other Zing process for one change.

    The caller saves with ``_write_state`` before leaving. Never held while
    calling Uoink.
    """
    lock = _state_path().with_name(".engagement.lock")
    try:
        with storage.file_lock(lock, "Zing's engagement spool is held by another process",
                               wait_s=10.0, required=False):
            yield _read_state()
    except storage.StudyBusy as error:
        raise EngagementStorageError(str(error)) from error


def _event_id(item_ref: str, sha256: str) -> str:
    identity = f"zing:opened:{item_ref}:{sha256}"
    return "zing-" + str(uuid.uuid5(uuid.NAMESPACE_URL, identity))


def _receipt(
    event_id: str,
    state: str,
    *,
    accepted: int = 0,
    duplicates: int = 0,
    spooled: int = 0,
    rejected: int = 0,
) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "state": state,
        "submitted": 1,
        "accepted": accepted,
        "duplicates": duplicates,
        "spooled": spooled,
        "rejected": rejected,
    }


def _validate_response(
    payload: Any,
    *,
    status: int,
    event_id: str,
) -> dict[str, Any]:
    from myzing.uoink_bridge import redact

    if not isinstance(payload, dict):
        raise _DeliveryError(
            "contract_mismatch",
            "Uoink engagement response is not a JSON object",
            retryable=status >= 500,
        )
    expected = _TOP_KEYS if payload.get("ok") is True else _ERROR_TOP_KEYS
    if set(payload) != expected:
        raise _DeliveryError(
            "contract_mismatch",
            "Uoink engagement response has unexpected fields",
            retryable=status >= 500,
        )
    if (
        payload.get("contract") != "uoink.engagement.ingest"
        or payload.get("version") != 1
    ):
        raise _DeliveryError(
            "contract_mismatch",
            "Uoink engagement response is not contract version 1",
            retryable=False,
        )
    if payload.get("ok") is not True:
        error = payload.get("error")
        if (
            not isinstance(error, dict)
            or set(error) != _ERROR_KEYS
            or not isinstance(error.get("code"), str)
            or not isinstance(error.get("message"), str)
            or not isinstance(error.get("retryable"), bool)
        ):
            raise _DeliveryError(
                "contract_mismatch",
                "Uoink engagement error is nonconformant",
                retryable=status >= 500,
            )
        raise _DeliveryError(
            redact(error["code"]),
            redact(error["message"]),
            retryable=error["retryable"],
        )
    data = payload.get("data")
    if not isinstance(data, dict) or set(data) != _DATA_KEYS:
        raise _DeliveryError(
            "contract_mismatch",
            "Uoink engagement accounting is nonconformant",
            retryable=False,
        )
    for key in ("submitted", "accepted", "duplicates"):
        value = data.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise _DeliveryError(
                "contract_mismatch",
                "Uoink engagement counts are nonconformant",
                retryable=False,
            )
    rejected = data.get("rejected")
    if not isinstance(rejected, list):
        raise _DeliveryError(
            "contract_mismatch",
            "Uoink engagement rejections are nonconformant",
            retryable=False,
        )
    for item in rejected:
        if (
            not isinstance(item, dict)
            or set(item) != {"event_id", "code", "message", "retryable"}
            or item.get("event_id") != event_id
            or not isinstance(item.get("code"), str)
            or not isinstance(item.get("message"), str)
            or not isinstance(item.get("retryable"), bool)
        ):
            raise _DeliveryError(
                "contract_mismatch",
                "Uoink engagement rejection is nonconformant",
                retryable=False,
            )
    if (
        data["submitted"] != 1
        or data["submitted"]
        != data["accepted"] + data["duplicates"] + len(rejected)
    ):
        raise _DeliveryError(
            "contract_mismatch",
            "Uoink engagement accounting is inconsistent",
            retryable=False,
        )
    for item in rejected:
        item["code"], item["message"] = redact(item["code"]), redact(item["message"])
    return data


def _post(event: dict[str, Any]) -> dict[str, Any]:
    from myzing.uoink_bridge import credential_safe_url, redact
    try:
        base = suite_peer.resolve_uoink_base().base
    except suite_peer.UoinkResolutionError as error:
        raise _DeliveryError(
            error.code,
            redact(str(error)),
            retryable=error.retryable,
        ) from error
    token = os.environ.get(suite_peer.UOINK_TOKEN_ENV, "").strip()
    if any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in token):  # never echo the value
        raise _DeliveryError(
            "invalid_configuration",
            "UOINK_TOKEN must not contain control characters",
            retryable=False,
        )
    if not token:
        raise _DeliveryError(
            "unconfigured",
            "No Uoink credential is configured",
            retryable=True,
        )
    body = json.dumps({
        "contract": "uoink.engagement.ingest",
        "version": 1,
        "events": [event],
    }, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    try:
        url = credential_safe_url(base.rstrip("/") + "/api/engagement/v1/events")
    except ValueError as error:
        raise _DeliveryError("invalid_configuration", str(error), retryable=False) from error
    request = urllib.request.Request(
        url,
        data=body,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    request.add_unredirected_header("X-Uoink-Token", token)
    status = 200
    try:
        try:
            with urls.open_no_redirect(
                request, timeout=_TIMEOUT) as response:
                status = int(response.status)
                raw = response.read(_MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as error:
            status = int(error.code)
            raw = error.read(_MAX_RESPONSE_BYTES + 1)
    except (TimeoutError, socket.timeout) as error:
        raise _DeliveryError(
            "timeout",
            "Uoink engagement delivery timed out",
            retryable=True,
        ) from error
    except (urllib.error.URLError, OSError) as error:
        raise _DeliveryError(
            "unavailable",
            "Uoink engagement delivery is unavailable",
            retryable=True,
        ) from error
    if len(raw) > _MAX_RESPONSE_BYTES:
        raise _DeliveryError(
            "response_too_large",
            "Uoink engagement response exceeded the safety limit",
            retryable=status >= 500,
        )
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise _DeliveryError(
            "contract_mismatch",
            "Uoink engagement response is not valid JSON",
            retryable=status >= 500,
        ) from error
    return _validate_response(
        payload,
        status=status,
        event_id=str(event["event_id"]),
    )


def record_opened(item_ref: str, sha256: str) -> dict[str, Any]:
    """Account for one verified kept-media handoff and return its receipt."""
    event_id = _event_id(item_ref, sha256)
    return _record_event({
        "event_id": event_id, "item_ref": item_ref, "event_type": "opened",
        "source_product": "zing", "occurred_at": _now(),
    })


def record_choice(item_ref: str, event_id: str, occurred_at: str) -> dict[str, Any]:
    """Account for citing a reference in a chosen draft, using v1's cite event.

    The project owns the choice details and artifact hashes. v1 permits exactly
    five fields; a draft choice is not a publish or social-performance claim.
    """
    return _record_event({
        "event_id": event_id, "item_ref": item_ref, "event_type": "cite",
        "source_product": "zing", "occurred_at": occurred_at,
    })


def _record_event(event: dict[str, Any]) -> dict[str, Any]:
    """Persist the event, deliver it, and record the answer.

    Another Zing process may change the spool while this one waits for Uoink,
    so the answer is merged into the spool as it is then, never into the copy
    read before. If both sent the event, Uoink counts the second one as a
    duplicate and the first answer recorded here stands.
    """
    event_id = event["event_id"]
    with _LOCK:
        with _spool() as state:
            settled = _settled(state, event_id)
            if settled is not None:
                return settled
            pending = state["pending"].get(event_id)
            if not isinstance(pending, dict):
                pending = {
                    "event": event,
                    "attempts": 0,
                    "last_error_code": "",
                }
                state["pending"][event_id] = pending
                _write_state(state)
            event = pending.get("event")
            if not isinstance(event, dict) or set(event) != _EVENT_KEYS:
                raise EngagementStorageError(
                    "Zing's pending engagement event is nonconformant")
        result: dict[str, Any] = {}
        refusal: dict[str, Any] | None = None
        try:
            result = _post(event)
            if result["rejected"]:
                refusal = result["rejected"][0]
        except _DeliveryError as error:
            refusal = {"code": error.code, "message": error.message, "retryable": error.retryable}
        with _spool() as state:
            settled = _settled(state, event_id)
            if settled is not None:
                return settled
            pending = state["pending"].get(event_id) or pending
            if refusal is not None and refusal["retryable"]:
                pending["attempts"] = int(
                    pending.get("attempts") or 0) + 1
                pending["last_error_code"] = refusal["code"]
                state["pending"][event_id] = pending
                _write_state(state)
                return _receipt(
                    event_id, "spooled", spooled=1)
            state["pending"].pop(event_id, None)
            if refusal is not None:
                state["rejections"][event_id] = {
                    **refusal,
                    "rejected_at": _now(),
                }
                _write_state(state)
                return _receipt(
                    event_id, "rejected", rejected=1)
            state["receipts"][event_id] = {
                "accepted": result["accepted"],
                "duplicates": result["duplicates"],
                "recorded_at": _now(),
            }
            _write_state(state)
        return _receipt(
            event_id,
            "accepted",
            accepted=result["accepted"],
            duplicates=result["duplicates"],
        )


def _settled(state: dict[str, Any], event_id: str) -> dict[str, Any] | None:
    """The receipt for an event Uoink already answered for good."""
    completed = state["receipts"].get(event_id)
    if isinstance(completed, dict):
        return _receipt(
            event_id,
            "accepted",
            accepted=int(completed.get("accepted") or 0),
            duplicates=int(completed.get("duplicates") or 0),
        )
    if isinstance(state["rejections"].get(event_id), dict):
        return _receipt(event_id, "rejected", rejected=1)
    return None


def status() -> dict[str, int]:
    """Path-free durable counts for ``zing_status`` and doctor surfaces."""
    state = _read_state()  # always replaced whole, so no lock to wait for
    return {
        "pending": len(state["pending"]),
        "receipts": len(state["receipts"]),
        "rejections": len(state["rejections"]),
    }
