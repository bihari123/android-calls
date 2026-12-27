"""Run with /usr/bin/python3 test_calls.py in a graphical session."""
import os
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
from phonebook import contact_name, parse_contacts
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


def check():
    assert GLib.getenv("DBUS_SESSION_BUS_ADDRESS") == private.get_bus_address()
    threading.Thread(target=serve, daemon=True).start()
    assert ready.wait(3)
    app = calls.Calls()
    with patch.object(calls, "phone_name", return_value="Test Android"), \
         patch.object(calls, "audio_name", return_value="Test audio"), \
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
            ring("incoming", "202 555 0101")
            assert app.title.get_label() == "202 555 0101" and app.loading
            release.set()
            wait(lambda: app.title.get_label() == "Example, AB")
            assert "202 555 0101" in app.detail.get_label()
            notify.assert_called_once()
            end()
            notify.reset_mock()
            app.contacts_button.emit("clicked")
            wait(lambda: app.matches.get_n_items() == 2)
            loader.assert_called_once_with("Test")
        app.search.set_text("example")
        app.filter_contacts()
        assert app.matches.get_n_items() == 2
        app.search.set_text("555 0101")
        wait(lambda: app.matches.get_n_items() == 1)
        app.results.emit("activate", 0)
        assert app.number.get_text() == "+12025550101" and not actions
        app.number.set_text("")
        for key in [(0, 3), (0, 0), (1, 3), (2, 3)]:
            app.pad.get_child_at(*key).emit("clicked")
        assert app.number.get_text() == "+1"
        for invalid in ("+", "12;3", "1+2", "123abc", "0" * 81):
            app.number.set_text(invalid)
            assert not app.dial.get_sensitive() and app.invalid.get_visible()
            app.dial.emit("clicked")
            assert not app.pending
        app.number.set_text("5550101")
        app.dial.emit("clicked")
        wait(lambda: not app.pending)
        assert app.number.get_text() == "5550101" and app.dial.is_sensitive()
        app.number.set_text("+1 (202) 555-0100")
        app.dial.emit("clicked")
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
        app.window.destroy()
        print("Passed caller names, contacts, dialing, validation, duplicate clicks, errors, notifications, answer, audio, end, stale actions, decline, call waiting and disconnect")


if __name__ == "__main__":
    check()
