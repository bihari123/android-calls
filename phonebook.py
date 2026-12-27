"""Read the connected Android phone's vCard 3.0 phonebook via BlueZ."""
import re
import tempfile
from pathlib import Path

from gi.repository import GLib

import obex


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


def parse_contacts(text):
    contacts = set()
    for card in re.split(r"(?im)^BEGIN:VCARD\r?$", text)[1:]:
        name = ""
        numbers = set()
        for line in re.sub(r"\r?\n[ \t]", "", card).splitlines():
            field, _, value = line.partition(":")
            key = field.split(";")[0].split(".")[-1].upper()
            if key == "END":
                break
            if key == "FN":
                name = re.sub(r"\\([,;\\])", r"\1", value).strip()
            if key == "TEL":
                number = dial_number(value.removeprefix("tel:"))
                if number:
                    numbers.add(number)
        for number in numbers:
            contacts.add((name or "Unnamed contact", number))
    return sorted(contacts, key=lambda item: (item[0].casefold(), item[1]))


def load_contacts(address):
    with tempfile.TemporaryDirectory(dir=GLib.get_user_runtime_dir()) as directory:
        session = obex.connect(address, "pbap")
        try:
            book = (session, "org.bluez.obex.PhonebookAccess1")
            obex.call(*book, "Select", "(ss)", "int", "pb")
            target = Path(directory) / "phonebook.vcf"
            obex.transfer_file(*book, "PullAll", "(sa{sv})", str(target), {
                "Format": GLib.Variant("s", "vcard30"),
                "Fields": GLib.Variant("as", ["FN", "TEL"])})
            return parse_contacts(target.read_text(errors="replace"))
        finally:
            obex.disconnect(session)
