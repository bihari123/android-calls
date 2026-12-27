"""Run with /usr/bin/python3 test_calls.py in a graphical session."""
import os
from pathlib import Path
import threading
import time
from unittest.mock import patch
from gi.repository import Gio, GLib

if __name__ == "__main__":
    display = os.environ.get("DISPLAY")
    private = Gio.TestDBus.new(Gio.TestDBusFlags.NONE)
    private.up()
    if display:
        os.environ["DISPLAY"] = display
    os.environ["GTK_A11Y"] = "none"

import calls
from phonebook import contact_name, load_history, parse_contacts
from sms import Mailbox, Message, encode_sms, decode_sms
from calls import ROOT, CALL, TRANSPORT, GATEWAY, SERVICE

OM = "org.freedesktop.DBus.ObjectManager"
PHONE = ROOT + "/ag1"
LINE = PHONE + "/call1"
V = GLib.Variant
ready = threading.Event()
actions = []


def serve():
    global bus
    context = GLib.MainContext.new()
    context.push_thread_default()
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    xml = f"""<node>
      <interface name="{OM}"><method name="GetManagedObjects">
        <arg direction="out" type="a{{oa{{sa{{sv}}}}}}"/></method></interface>
      <interface name="{CALL}"><method name="Answer"/><method name="Hangup"/></interface>
      <interface name="{TRANSPORT}"><method name="Activate"/></interface>
      <interface name="{GATEWAY}"><method name="HoldAndAnswer"/>
        <method name="Dial"><arg type="s" direction="in"/><arg type="o" direction="out"/></method>
      </interface>
    </node>"""
    def handle(conn, sender, path, iface, method, args, invocation):
        if method == "GetManagedObjects":
            invocation.return_value(V("(a{oa{sa{sv}}})", ({},)))
        elif method == "Dial":
            number, = args.unpack()
            actions.append((path, method, number))
            if number == "5550101":
                invocation.return_dbus_error(SERVICE + ".Error.Failed", "Rejected")
            else:
                invocation.return_value(V("(o)", (LINE,)))
        else:
            actions.append((path, method))
            invocation.return_value(None)
    for iface in Gio.DBusNodeInfo.new_for_xml(xml).interfaces:
        paths = {OM: [ROOT, PHONE], CALL: [LINE]}.get(iface.name, [PHONE])
        for path in paths:
            bus.register_object(path, iface, handle)
    result = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                           "org.freedesktop.DBus", "RequestName", V("(su)", (SERVICE, 4)),
                           None, Gio.DBusCallFlags.NONE, 1000, None)
    assert result.unpack() == (1,), "Test needs its own bus"
    ready.set()
    GLib.MainLoop.new(context, False).run()


def wait(condition):
    until = time.monotonic() + 3
    while not condition():
        assert time.monotonic() < until, (condition, actions)
        GLib.MainContext.default().iteration(False)
        time.sleep(.005)


def emit(path, signal, signature, *args):
    interface = "org.freedesktop.DBus.Properties" if signal == "PropertiesChanged" else OM
    bus.emit_signal(None, path, interface, signal, V(signature, args))


def check_history(app):
    data = ("BEGIN:VCARD\nTEL:555 0100\nX-IRMC-CALL-DATETIME;TYPE=MISSED:20260102T090000\nEND:VCARD\n"
            "BEGIN:VCARD\nTEL:5550100\nX-IRMC-CALL-DATETIME;DIALED:20260101T120000\nEND:VCARD\n"
            "BEGIN:VCARD\nTEL:-1\nX-IRMC-CALL-DATETIME;TYPE=RECEIVED:20260101T110000\nEND:VCARD\n")
    with patch("obex.connect", return_value="/session"), patch("obex.disconnect"), \
         patch("obex.call") as select, \
         patch("obex.transfer_file", side_effect=lambda *args: Path(args[4]).write_text(data)):
        items = load_history("Test")
        assert select.call_args.args[-2:] == ("int", "cch")
        assert [i[2] for i in items] == ["MISSED", "DIALED", "RECEIVED"]
    with patch.object(calls, "load_history", return_value=items):
        app.recent.emit("clicked")
        dialog = app.window.get_visible_dialog()
        view = dialog.get_child()
        wait(lambda: isinstance(view.get_content(), calls.Gtk.ScrolledWindow))
        rows = view.get_content().get_child().get_child()
        first = rows.get_row_at_index(0)
        assert first.get_title() == "Example, AB" and "Missed" in first.get_subtitle()
        assert not rows.get_row_at_index(2).get_activatable()
        first.activate()
        assert app.number.get_text() == "5550100" and not actions
        app.number.set_text("")
        wait(lambda: not app.window.get_visible_dialog())


def check_sms():
    text = "Hello 👋\nEND:MSG\n/END:MSG\nनमस्ते"
    data = encode_sms("+1 (202) 555-0100", text, "SMS_GSM")
    assert b"TEL:+12025550100\r\n" in data and decode_sms(data) == text
    size = int(data.split(b"LENGTH:")[1].splitlines()[0])
    assert len(data[data.index(b"BEGIN:MSG"):data.index(b"END:BBODY")]) == size
    for number in ("", "100\r\nTEL:101", "BANK", "*123#"):
        try:
            encode_sms(number, text, "SMS_GSM")
        except ValueError:
            continue
        raise AssertionError("Invalid recipient accepted")

    box = Mailbox("Test")
    box.session, box.kind = "/test", "SMS_GSM"
    with patch("sms.obex.transfer_file") as transfer:
        def check_transfer(*args):
            source = Path(args[4])
            assert args[2] == "PushMessage" and args[5] == "outbox"
            assert source.read_bytes() == data
        transfer.side_effect = check_transfer
        assert box.send("+12025550100", text)
        assert not Path(transfer.call_args.args[4]).exists()
    listing = {"/a": {"Type": "sms-gsm", "SenderAddress": "555 0100", "Subject": "hello"},
               "/b": {"Type": "mms", "SenderAddress": "555 0123"}}
    with patch("sms.obex.call", side_effect=[(listing,), ({},)]):
        assert box.sync() == [Message("/a", "5550100", "", "hello", True)]
    with patch("sms.obex.transfer_file", side_effect=lambda *args: Path(args[4]).write_bytes(data)):
        assert box.read(Message("/a", "5550100", "", "", True)) == text


def check():
    assert GLib.getenv("DBUS_SESSION_BUS_ADDRESS") == private.get_bus_address()
    check_sms()
    threading.Thread(target=serve, daemon=True).start()
    assert ready.wait(3)
    app = calls.Calls()
    with patch.object(calls, "phone_name", return_value="Test Android"), \
         patch.object(calls, "audio_name", return_value="Test audio"), \
         patch.object(Mailbox, "sync", side_effect=OSError("Access denied")) as sync, \
         patch.object(Mailbox, "send", return_value=True) as send, \
         patch.object(app, "send_notification") as notify, patch.object(app, "withdraw_notification") as clear:
        assert app.register(None) and not app.get_is_remote()
        app.activate()
        assert app.title.get_label() == "Connect your phone"
        def ring(state, number="555 0100"):
            emit(PHONE, "InterfacesAdded", "(oa{sa{sv}})", LINE,
                 {CALL: {"State": V("s", state), "LineIdentification": V("s", number)}})
            wait(lambda: app.current[1] == state)
            assert app.answer.get_visible()
        def end():
            emit(PHONE, "InterfacesRemoved", "(oas)", LINE, [CALL])
            wait(lambda: app.current[0] is None)
            assert not app.controls.get_visible()
        cards = parse_contacts("BEGIN:VCARD\r\nFN:Example\\, A\r\n B\r\nTEL;TYPE=HOME:555 0100\r\n"
                               "TEL:5550100\r\nTEL;TYPE=CELL:+1-202-555-0101\r\nEND:VCARD")
        assert cards == [("Example, AB", "+12025550101"), ("Example, AB", "5550100")]
        assert contact_name(cards, "(202) 555-0101") == "Example, AB"
        assert contact_name(cards, "5550101") is None
        assert contact_name(cards, "") is None
        assert contact_name(cards + [("Other", "5550100")], "555 0100") is None
        assert contact_name([("Unnamed contact", "5550100")], "5550100") is None
        local = [("Demo", "9876543210")]
        assert contact_name(local, "+91 98765 43210") == "Demo"
        assert contact_name([("Demo", "+919876543210")], "09876543210") == "Demo"
        assert contact_name(cards, "+91 2025550101") is None
        assert contact_name(cards + [("Other", "+912025550101")], "2025550101") is None
        release = threading.Event()
        def delayed_contacts(address):
            release.wait(2)
            return cards
        with patch.object(calls, "load_contacts", side_effect=delayed_contacts) as loader:
            emit(ROOT, "InterfacesAdded", "(oa{sa{sv}})", PHONE,
                 {GATEWAY: {"Address": V("s", "Test")}, TRANSPORT: {"State": V("s", "idle")}})
            wait(lambda: app.title.get_label() == "Ready for calls")
            assert app.dialer.get_visible() and not app.dial.get_sensitive() and app.loading
            wait(lambda: not app.sms.busy)
            sync.assert_called_once()
            assert app.access_rows[2][1].get_label() == "Request"
            app.pages.set_visible_child_name("messages")
            ring("incoming", "202 555 0101")
            assert app.pages.get_visible_child_name() == "calls"
            assert app.title.get_label() == "202 555 0101" and app.loading
            release.set()
            wait(lambda: app.title.get_label() == "Example, AB")
            assert "202 555 0101" in app.detail.get_label()
            notify.assert_called_once()
            end()
            notify.reset_mock()
            check_history(app)
            app.contacts_button.emit("clicked")
            wait(lambda: app.matches.get_n_items() == 2)
            loader.assert_called_once_with("Test")
        app.search.set_text("example")
        assert app.matches.get_n_items() == 2
        app.search.set_text("missing")
        app.search.emit("activate")
        assert app.window.get_visible_dialog() == app.picker and not app.number.get_text()
        app.search.set_text("555 0101")
        app.search.emit("activate")
        assert app.number.get_text() == "+12025550101" and not actions
        sms = app.sms
        sync.side_effect = None
        old = Message("/one", "5550100", "20260101T120000", "hello", True)
        sync.return_value = [old]
        app.access_rows[2][1].emit("clicked")
        wait(lambda: sms.items == [old])
        assert app.access_rows[2][0].get_subtitle() == "Connected" and not notify.called
        new = Message("/two", "5550100", "20260101T120100", "second", True)
        sync.return_value = [new, old]
        sms.poll()
        wait(lambda: sms.notice)
        notify.assert_called_once()
        notify.reset_mock()
        assert not sms.previews
        app.activate_action("reply", V("s", sms.notice[0]))
        assert sms.peer == "5550100" and sms.list.get_row_at_index(1)
        assert app.pages.get_visible_child_name() == "messages"
        sms.text.emit("activate")
        assert not app.window.get_visible_dialog()
        sms.text.set_text("sample reply")
        sms.text.emit("activate")
        prompt = app.window.get_visible_dialog()
        assert prompt.get_default_response() == "send" and not send.called
        prompt.emit("response", "send")
        prompt.force_close()
        wait(lambda: not sms.busy)
        send.assert_called_once_with("5550100", "sample reply")
        assert not sms.text.get_text() and not notify.called
        sms.open(None)
        sms.search.set_text("missing")
        sms.search.emit("activate")
        assert sms.peer is None and sms.status.get_label() == "No matches"
        sms.search.set_text("Example")
        sms.render()
        assert sms.list.get_row_at_index(0) and not sms.list.get_row_at_index(1)
        sms.search.emit("activate")
        assert sms.peer == "5550100"
        sms.open("")
        sms.recipient.set_text("5550101")
        sms.recipient.emit("activate")
        assert app.window.get_focus().is_ancestor(sms.text)
        app.pages.set_visible_child_name("calls")
        app.number.set_text("")
        for key in [(0, 3), (0, 0), (1, 3), (2, 3)]:
            app.pad.get_child_at(*key).emit("clicked")
        assert app.number.get_text() == "+1"
        for invalid in ("+", "12;3", "1+2", "123abc", "0" * 81):
            app.number.set_text(invalid)
            assert not app.dial.get_sensitive() and app.invalid.get_visible()
            app.number.emit("activate")
            assert not app.pending
        app.number.set_text("5550101")
        app.dial.emit("clicked")
        wait(lambda: not app.pending)
        assert app.number.get_text() == "5550101" and app.dial.is_sensitive()
        app.number.set_text("+1 (202) 555-0100")
        app.number.emit("activate")
        app.dial.emit("clicked")
        assert not app.dialer.is_sensitive()
        wait(lambda: not app.pending)
        assert actions == [(PHONE, "Dial", "5550101"), (PHONE, "Dial", "+12025550100")]
        assert not app.number.get_text()
        emit(PHONE, "InterfacesAdded", "(oa{sa{sv}})", LINE,
             {CALL: {"State": V("s", "dialing"), "LineIdentification": V("s", "+12025550100")}})
        wait(lambda: app.current[1] == "dialing")
        assert not app.dialer.get_visible() and app.hangup.get_label() == "End call"
        assert not notify.called
        app.hangup.emit("clicked")
        wait(lambda: actions[-1] == (LINE, "Hangup"))
        end()
        actions.clear()
        app.window.close()
        app.number.set_text("5550100")
        ring("incoming")
        assert app.title.get_label() == "Example, AB" and "555 0100" in app.detail.get_label()
        assert not app.dialer.get_visible()
        app.dial.emit("clicked")
        assert not app.pending
        notify.assert_called_once()
        token = V("s", app.token)
        app.activate_action("answer", token)
        wait(lambda: actions == [(LINE, "Answer")] and not app.pending)
        assert app.window.get_visible()
        emit(LINE, "PropertiesChanged", "(sa{sv}as)", CALL, {"State": V("s", "active")}, [])
        wait(lambda: app.audio.get_visible())
        assert app.title.get_label() == "Example, AB"
        assert not app.answer.get_visible()
        clear.assert_called_with("incoming")
        app.audio.emit("clicked")
        wait(lambda: actions[-1] == (PHONE, "Activate") and not app.pending)
        emit(PHONE, "PropertiesChanged", "(sa{sv}as)", TRANSPORT, {"State": V("s", "active")}, [])
        wait(lambda: not app.audio.get_visible())
        app.hangup.emit("clicked")
        wait(lambda: actions[-1] == (LINE, "Hangup"))
        end()
        ring("incoming", "555 0199")
        assert app.title.get_label() == "555 0199"
        app.activate_action("answer", token)
        assert not app.pending
        app.activate_action("decline", V("s", app.token))
        wait(lambda: len(actions) == 4 and actions[-1] == (LINE, "Hangup"))
        end()
        ring("waiting")
        assert app.title.get_label() == "Example, AB"
        app.answer.emit("clicked")
        wait(lambda: actions[-1] == (PHONE, "HoldAndAnswer"))
        emit(ROOT, "InterfacesRemoved", "(oas)", PHONE, [GATEWAY, TRANSPORT])
        wait(lambda: not app.phones)
        assert not app.controls.get_visible() and not app.dialer.get_visible()
        assert not app.number.get_text()
        assert app.contacts is None and app.matches.get_n_items() == 0
        assert sms.items is None and sms.notice is None and not sms.drafts
        app.window.destroy()
        print("Passed access requests, SMS import, search, replies, encoding, caller names, contacts, dialing, notifications, audio, call waiting and disconnect")


if __name__ == "__main__":
    check()
