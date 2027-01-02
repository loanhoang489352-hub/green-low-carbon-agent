"""Private per-owner MCP. Only Green Agent event resources and append-only notes."""
import base64
from datetime import datetime, timedelta, timezone
from http.client import HTTPSConnection, HTTPException
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit
import uuid
from zoneinfo import ZoneInfo

from capability_stdio import serve, tool

ID = {"event_id": {"type": "string", "description": "自选提醒编号，限英数字和短横线，最多 48 位"}}
TITLE = {"title": {"type": "string", "description": "标题，最多 100 字"}}
CALENDAR = [
    tool("calendar_get", "按编号读回本应用的日历提醒", ID, ID),
    tool("calendar_put", "在用户确认后创建或按最新版本更新本应用提醒", {
        **ID, **TITLE, "start": {"type": "string", "description": "带时区的 ISO 8601 开始时间"},
        "duration_min": {"type": "integer", "description": "持续分钟数，1 至 1440"},
        "etag": {"type": "string", "description": "更新时必须传最近读回的强 ETag"}},
        ("event_id", "title", "start", "duration_min")),
]
NOTES = [
    tool("obsidian_save", "将已核对的碳账单、改造清单或行程保存为新笔记",
         {**TITLE, "body": {"type": "string", "description": "纯文本，最多 12000 字"}}, ("title", "body")),
]


def _env(name):
    text = os.getenv(name, "")
    return "" if text.startswith("\x24{") else text


def _title(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 100 or re.search(r"[\x00-\x1f\x7f]", value):
        raise ValueError()
    return value.strip()


def note(title, body):
    title = _title(title)
    if not isinstance(body, str) or not 1 <= len(body.strip()) <= 12000 or "\x00" in body:
        raise ValueError()
    vault = _env("OBSIDIAN_VAULT_PATH")
    if not vault or not Path(vault).is_absolute() or not Path(vault).is_dir():
        return {"status": "not_configured"}
    root = Path(vault).resolve()
    dest = root / "GreenAgent"
    dest.mkdir(exist_ok=True)
    if dest.resolve() != dest or dest.is_symlink():
        raise ValueError()
    filename = f"{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:12]}.md"
    # Indented literal block. No rendered external images, transclusions or HTML.
    contents = "# 绿色行动记录\n\n" + "\n".join("    " + line for line in (title + "\n\n" + body).splitlines())
    with (dest / filename).open("x", encoding="utf-8") as f:
        f.write(contents + "\n")
    return {"status": "saved", "filename": filename}


def _fold(line):
    chunks, current = [], ""
    for c in line:
        if len((current + c).encode("utf-8")) > 75:
            chunks.append(current)
            current = " "
        current += c
    return "\r\n".join(chunks + [current])


def _event(event_id, title, start, duration_min):
    title = _title(title)
    if type(duration_min) is not int or not 1 <= duration_min <= 1440:
        raise ValueError()
    dt = datetime.fromisoformat(start)
    if dt.tzinfo is None:
        raise ValueError()
    dt = dt.astimezone(timezone.utc)
    dt_end = dt + timedelta(minutes=duration_min)
    escape = re.sub(r"([\\;,])", r"\\\1", title)
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Green Agent//Reminder//ZH",
             "BEGIN:VEVENT", f"UID:green-{event_id}@greenagent.top",
             f"DTSTAMP:{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}", f"DTSTART:{dt:%Y%m%dT%H%M%SZ}",
             f"DTEND:{dt_end:%Y%m%dT%H%M%SZ}", "SUMMARY:" + escape, "BEGIN:VALARM",
             "ACTION:DISPLAY", "TRIGGER:PT0S", "DESCRIPTION:" + escape,
             "END:VALARM", "END:VEVENT", "END:VCALENDAR"]
    return ("\r\n".join(map(_fold, lines)) + "\r\n").encode("utf-8")


def _parse_time(key, value):
    if value.endswith("Z"):
        return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    tz = key.split(";TZID=", 1)[1]
    zone = timezone(timedelta(hours=8)) if tz == "Asia/Shanghai" else ZoneInfo(tz)
    return datetime.strptime(value, "%Y%m%dT%H%M%S").replace(tzinfo=zone)


def _read(event_id, raw, etag):
    text = re.sub(r"\r?\n[ \t]", "", raw.decode("utf-8"))
    if text.count("BEGIN:VEVENT") != 1 or "END:VEVENT" not in text:
        raise ValueError()
    block = text.split("BEGIN:VEVENT", 1)[1].split("END:VEVENT", 1)[0].split("BEGIN:VALARM", 1)[0]
    fields = {}
    for line in block.splitlines():
        key, _, value = line.partition(":")
        prop = key.split(";", 1)[0]
        if prop in {"RRULE", "RDATE", "RECURRENCE-ID", "ATTENDEE", "ORGANIZER"}:
            raise ValueError()
        fields[prop] = _parse_time(key, value) if prop in ("DTSTART", "DTEND") else value
    if fields["UID"] != f"green-{event_id}@greenagent.top":
        raise ValueError()
    length = (fields["DTEND"] - fields["DTSTART"]).total_seconds() / 60
    if not 1 <= length <= 1440 or not length.is_integer():
        raise ValueError()
    return {"status": "found", "event_id": event_id, "start": fields["DTSTART"].isoformat(),
            "duration_min": int(length), "title": _title(re.sub(r"\\([\\;,])", r"\1", fields["SUMMARY"])),
            "etag": etag if _etag(etag) else None, "event_status": fields.get("STATUS", "")}


def _etag(value):
    return isinstance(value, str) and bool(re.fullmatch(r'"[!#-~]{1,180}"', value))


def _request(method, url, headers, payload=None):
    client = HTTPSConnection(url.hostname, port=url.port or 443, timeout=6)
    try:
        client.request(method, url.path, payload, headers)
        r = client.getresponse()
        raw = r.read(65537)
        if len(raw) > 65536:
            raise ValueError()
        return r.status, raw, r.getheader("ETag")
    finally:
        client.close()


def calendar(name, args):
    event_id = args["event_id"]
    if not re.fullmatch(r"[a-zA-Z0-9-]{1,48}", event_id):
        raise ValueError()
    base = _env("CALDAV_URL")
    user, password = _env("CALDAV_USERNAME"), _env("CALDAV_PASSWORD")
    url = urlsplit(base)
    if (not user or not password or url.scheme != "https" or not url.hostname or url.username is not None
            or url.query or url.fragment or not url.path.strip("/")):
        return {"status": "not_configured"}
    url = url._replace(path=url.path.rstrip("/") + "/green-" + event_id + ".ics")
    headers = {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}
    if name == "calendar_get":
        code, raw, etag = _request("GET", url, headers)
        if code == 404:
            return {"status": "missing"}
        return _read(event_id, raw, etag) if code == 200 else {"status": "unavailable"}
    payload = _event(event_id, args["title"], args["start"], args["duration_min"])
    if "etag" in args:
        if not _etag(args["etag"]):
            raise ValueError()
        current = calendar("calendar_get", {"event_id": event_id})
        if current.get("etag") != args["etag"]:
            return {"status": "conflict"}
        headers["If-Match"] = args["etag"]
    else:
        headers["If-None-Match"] = "*"
    headers["Content-Type"] = "text/calendar; charset=utf-8"
    code, _, _ = _request("PUT", url, headers, payload)
    return {"status": "saved" if code in (200, 201, 204) else
            "conflict" if code in (409, 412) else "unavailable"}


def dispatch(name, args):
    try:
        if name == "obsidian_save":
            return note(**args)
        return calendar(name, args)
    except (OSError, HTTPException, LookupError, OverflowError):
        return {"status": "unavailable"}


if __name__ == "__main__":
    if sys.argv[1:] == ["caldav"]:
        serve("caldav", CALENDAR, dispatch)
    elif sys.argv[1:] == ["obsidian"]:
        serve("obsidian", NOTES, dispatch)
