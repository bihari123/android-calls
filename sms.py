"""Bluetooth Message Access Profile (MAP) for the selected phone."""
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from gi.repository import GLib

import obex
from phonebook import dial_number

MAP = "org.bluez.obex.MessageAccess1"


@dataclass(frozen=True)
class Message:
    path: str
    address: str
    timestamp: str
    preview: str
    incoming: bool


def encode_sms(number, text, kind):
    number = dial_number(number)
    if not number or not text.strip() or "\0" in text or kind not in ("SMS_GSM", "SMS_CDMA"):
        raise ValueError("Invalid SMS")
    text = re.sub(r"\r\n?|\n", "\r\n", text)
    text = re.sub(r"(?m)^(?=/*END:MSG)", "/", text)
    body = f"BEGIN:MSG\r\n{text}\r\nEND:MSG\r\n".encode()
    headers = ["BEGIN:BMSG", "VERSION:1.0", "STATUS:UNREAD", f"TYPE:{kind}",
               "FOLDER:telecom/msg/outbox", "BEGIN:BENV", "BEGIN:VCARD", "VERSION:2.1",
               "N:", f"TEL:{number}", "END:VCARD", "BEGIN:BBODY", "CHARSET:UTF-8",
               f"LENGTH:{len(body)}", ""]
    return "\r\n".join(headers).encode() + body + b"END:BBODY\r\nEND:BENV\r\nEND:BMSG\r\n"


def decode_sms(data):
    text = data.decode("utf-8", errors="replace").replace("\r\n", "\n")
    _, start, tail = text.partition("\nBEGIN:MSG\n")
    body, end, _ = tail.rpartition("\nEND:MSG")
    if not start or not end:
        raise ValueError("Missing SMS text")
    return re.sub(r"(?m)^/(?=/*END:MSG)", "", body).replace("\0", "")


class Mailbox:
    def __init__(self, address):
        self.address = address
        self.session = None

    def close(self):
        if self.session:
            session, self.session = self.session, None
            try:
                obex.disconnect(session)
            except GLib.Error:
                pass  # BlueZ also drops the session when the phone disconnects.

    def sync(self):
        if not self.session:
            self.session = obex.connect(self.address, "map")
            types, = obex.call(self.session, "org.freedesktop.DBus.Properties", "Get",
                               "(ss)", MAP, "SupportedTypes")
            self.kind = next((t for t in ("SMS_GSM", "SMS_CDMA") if t in types), None)
            if not self.kind:
                raise OSError("SMS unsupported")
            for folder in ("telecom", "msg"):
                obex.call(self.session, MAP, "SetFolder", "(s)", folder)
        result = []
        # The Moto treats the MAP Types mask as exclusions. Filter the returned types locally.
        filters = {"MaxCount": GLib.Variant("q", 100), "SubjectLength": GLib.Variant("y", 255)}
        for folder, field in (("inbox", "SenderAddress"), ("sent", "RecipientAddress")):
            entries, = obex.call(self.session, MAP, "ListMessages", "(sa{sv})", folder, filters)
            for path, info in entries.items():
                if info.get("Type") not in ("sms-gsm", "sms-cdma"):
                    continue
                address = info.get(field, "").strip()
                result.append(Message(path, dial_number(address) or address,
                                      info.get("Timestamp", ""), info.get("Subject", ""),
                                      folder == "inbox"))
        return sorted(result, key=lambda msg: msg.timestamp, reverse=True)

    def read(self, message):
        with tempfile.TemporaryDirectory(dir=GLib.get_user_runtime_dir()) as directory:
            target = Path(directory) / "message.bmsg"
            obex.transfer_file(message.path, "org.bluez.obex.Message1", "Get", "(sb)", str(target), False)
            return decode_sms(target.read_bytes())

    def send(self, number, text):
        with tempfile.TemporaryDirectory(dir=GLib.get_user_runtime_dir()) as directory:
            source = Path(directory) / "outgoing.bmsg"
            source.write_bytes(encode_sms(number, text, self.kind))
            obex.transfer_file(self.session, MAP, "PushMessage", "(ssa{sv})",
                               str(source), "outbox", {"Charset": GLib.Variant("s", "utf8"),
                                                      "Retry": GLib.Variant("b", False)})
            return True
