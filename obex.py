"""Blocking BlueZ OBEX operations. Run transfers off the GTK thread."""
from gi.repository import Gio, GLib

CLIENT = ("/org/bluez/obex", "org.bluez.obex.Client1")


def call(path, interface, method, signature, *values):
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    return bus.call_sync("org.bluez.obex", path, interface, method,
                         GLib.Variant(signature, values), None,
                         Gio.DBusCallFlags.NONE, 35000, None).unpack()


def connect(address, target):
    session, = call(*CLIENT, "CreateSession", "(sa{sv})", address, {"Target": GLib.Variant("s", target)})
    return session


def disconnect(session):
    call(*CLIENT, "RemoveSession", "(o)", session)


def transfer_file(path, interface, method, signature, *values):
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    context = GLib.MainContext.new()
    context.push_thread_default()
    loop = GLib.MainLoop.new(context, False)
    status = None

    def changed(bus, sender, path, interface, signal, params):
        nonlocal status
        if path == transfer:
            status = params.unpack()[1].get("Status")
            if status in ("complete", "error"):
                loop.quit()

    # BlueZ removes the transfer as soon as it completes, so subscribe before starting.
    watch = bus.signal_subscribe("org.bluez.obex", "org.freedesktop.DBus.Properties",
                                 "PropertiesChanged", None, "org.bluez.obex.Transfer1",
                                 Gio.DBusSignalFlags.NONE, changed)
    timeout = GLib.timeout_source_new_seconds(60)
    timeout.set_callback(lambda *_: loop.quit())
    timeout.attach(context)
    try:
        transfer, props = call(path, interface, method, signature, *values)
        status = props.get("Status")
        if status not in ("complete", "error"):
            loop.run()
        if status != "complete":
            raise OSError("Bluetooth transfer failed or timed out")
    finally:
        timeout.destroy()
        bus.signal_unsubscribe(watch)
        context.pop_thread_default()
