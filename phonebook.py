"""Read the connected Android phone's vCard 3.0 phonebook via BlueZ."""
import re
import tempfile
import threading
from pathlib import Path

from gi.repository import GLib

import obex

# BlueZ can reuse a PBAP session. Keep Select and PullAll together.
_pbap = threading.Lock()


def dial_number(text):
    number = re.sub(r"[ ().\u00a0\u2010\u2011-]", "", text)
    return number if len(number) <= 80 and re.fullmatch(r"\+?[0-9]+", number) else None


def contact_name(contacts, caller):
    number = dial_number(caller)
    if not contacts or not number:
        return None

    def parts(value):
        digits = value.removeprefix("+").removeprefix("00")
        # shortcut: compare national forms only for ten-digit numbers, use regional parsing for other plans.
        if len(digits) == 11 and digits.startswith("0"):
            digits = digits[1:]
        return digits[:-10], digits[-10:]

    prefix, local = parts(number)
    exact, national = set(), set()
    for name, saved in contacts:
        if name == "Unnamed contact":
            continue
        code, subscriber = parts(saved)
        if subscriber != local:
            continue
        if prefix == code:
            exact.add(name)
        elif len(local) == 10 and not (prefix and code) and len(prefix or code) <= 3:
            national.add(name)
    matches = exact or national
    return next(iter(matches)) if len(matches) == 1 else None


def _cards(text):
    for card in re.split(r"(?im)^BEGIN:VCARD\r?$", text)[1:]:
        name = kind = when = ""
        numbers = []
        for line in re.sub(r"\r?\n[ \t]", "", card).splitlines():
            field, _, value = line.partition(":")
            key = field.split(";")[0].split(".")[-1].upper()
            if key == "END":
                break
            if key == "FN":
                name = re.sub(r"\\([,;\\])", r"\1", value).strip()
            elif key == "TEL":
                value = value.removeprefix("tel:").strip()
                number = dial_number(value)
                if number and not value.startswith("-"):
                    numbers.append(number)
            elif key == "X-IRMC-CALL-DATETIME":
                when = value.strip()
                match = re.search(r";(?:TYPE=)?(RECEIVED|DIALED|MISSED)\b", field.upper())
                if match:
                    kind = match[1]
        yield name, numbers, kind, when


def parse_contacts(text):
    contacts = {(name or "Unnamed contact", number)
                for name, numbers, _, _ in _cards(text) for number in numbers}
    return sorted(contacts, key=lambda item: (item[0].casefold(), item[1]))


def _pull(address, folder, fields, **filters):
    filters["Format"] = GLib.Variant("s", "vcard30")
    filters["Fields"] = GLib.Variant("as", fields)
    with _pbap, tempfile.TemporaryDirectory(dir=GLib.get_user_runtime_dir()) as directory:
        session = obex.connect(address, "pbap")
        try:
            book = (session, "org.bluez.obex.PhonebookAccess1")
            obex.call(*book, "Select", "(ss)", "int", folder)
            target = Path(directory) / "phonebook.vcf"
            obex.transfer_file(*book, "PullAll", "(sa{sv})", str(target), filters)
            return target.read_text(errors="replace")
        finally:
            obex.disconnect(session)


def load_contacts(address):
    return parse_contacts(_pull(address, "pb", ["FN", "TEL"]))


def load_history(address):
    text = _pull(address, "cch", ["FN", "TEL", "X-IRMC-CALL-DATETIME"],
                 MaxCount=GLib.Variant("q", 100))
    return [(name, numbers[0] if numbers else "", kind, when)
            for name, numbers, kind, when in _cards(text)]
