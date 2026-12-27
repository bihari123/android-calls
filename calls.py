#!/usr/bin/python3
"""GNOME call controls for PipeWire's Bluetooth hands-free service."""
import re
import subprocess
import sys
import threading
import uuid
from pathlib import Path

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango
from messages import Messages, timestamp
from phonebook import contact_name, dial_number, load_contacts, load_history

APP = "io.github.kyoroto.AndroidCalls"
SERVICE = "org.pipewire.Telephony"
ROOT = "/org/pipewire/Telephony"
GATEWAY = SERVICE + ".AudioGateway1"
TRANSPORT = SERVICE + ".AudioGatewayTransport1"
CALL = SERVICE + ".Call1"
LOGIN = Path(GLib.get_user_config_dir()) / "autostart" / (APP + ".desktop")
STATES = {"incoming": "Incoming call", "waiting": "Call waiting", "active": "In call",
          "dialing": "Dialing", "alerting": "Calling", "held": "On hold"}


def manager(path):
    return Gio.DBusObjectManagerClient.new_for_bus_sync(
        Gio.BusType.SESSION, Gio.DBusObjectManagerClientFlags.DO_NOT_AUTO_START,
        SERVICE, path, None, None, None)


def prop(proxy, name):
    value = proxy.get_cached_property(name) if proxy else None
    return value.unpack() if value is not None else ""


def phone_name(address):
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
        devices, = bus.call_sync("org.bluez", "/", "org.freedesktop.DBus.ObjectManager",
                                 "GetManagedObjects", None, None, Gio.DBusCallFlags.NONE,
                                 1000, None).unpack()
        for obj in devices.values():
            device = obj.get("org.bluez.Device1", {})
            if device.get("Address") == address:
                return device.get("Alias") or "Android phone"
    except GLib.Error:
        pass
    return "Bluetooth phone"


def audio_name(kind):
    try:
        info = subprocess.check_output(["wpctl", "inspect", f"@DEFAULT_AUDIO_{kind}@"],
                                       text=True, timeout=1, stderr=subprocess.DEVNULL)
        match = re.search(r'node\.description = "(.*)"', info)
        if match:
            return match[1]
    except (OSError, subprocess.SubprocessError):
        pass
    return "Check Sound settings"


class Calls(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP)
        self.phones = {}
        self.phone = None
        self.contacts = None
        self.loading = False
        self.current = None
        self.pending = None
        self.token = ""
        self.background = "--background" in sys.argv

    def do_startup(self):
        Adw.Application.do_startup(self)
        GLib.set_application_name("Android Calls")
        for name in ("answer", "decline"):
            action = Gio.SimpleAction.new(name, GLib.VariantType.new("s"))
            action.connect("activate", self.notification_action)
            self.add_action(action)
        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", lambda *_: self.quit())
        self.add_action(quit_action)
        self.set_accels_for_action("app.quit", ["<Control>q"])
        login = Gio.SimpleAction.new_stateful("login", None, GLib.Variant("b", LOGIN.exists()))
        login.connect("change-state", self.toggle_login)
        self.add_action(login)
        self.build_window()
        self.gateways = manager(ROOT)
        self.gateways.connect("object-added", self.connected)
        self.gateways.connect("object-removed", self.disconnected)
        self.gateways.connect("interface-proxy-properties-changed", self.refresh)
        self.gateways.connect("notify::name-owner", self.refresh)
        for obj in self.gateways.get_objects():
            self.connected(self.gateways, obj)
        self.refresh()

    def do_activate(self):
        if not self.background:
            self.window.present()
        self.background = False

    def do_shutdown(self):
        self.withdraw_notification("incoming")
        self.withdraw_notification("sms")
        Adw.Application.do_shutdown(self)

    def toggle_login(self, action, value):
        try:
            if value.unpack():
                LOGIN.parent.mkdir(parents=True, exist_ok=True)
                LOGIN.write_text("[Desktop Entry]\nType=Application\nName=Android Calls\n"
                                 f'Exec=/usr/bin/python3 "{Path(__file__).resolve()}" --background\n')
            else:
                LOGIN.unlink(missing_ok=True)
            action.set_state(value)
        except OSError:
            self.toast("Could not change the login setting.")

    def build_window(self):
        self.window = Adw.ApplicationWindow(application=self, title="Android Calls",
                                           default_width=460, hide_on_close=True, icon_name="phone")
        self.overlay = Adw.ToastOverlay()
        self.window.set_content(self.overlay)
        view = Adw.ToolbarView()
        self.overlay.set_child(view)
        bar = Adw.HeaderBar()
        self.contacts_button = Gtk.Button(label="Contacts")
        self.contacts_button.connect("clicked", self.show_contacts)
        bar.pack_start(self.contacts_button)
        self.build_contacts()
        self.pages = Gtk.Stack()
        bar.set_title_widget(Gtk.StackSwitcher(stack=self.pages))
        self.sms = Messages(self)
        self.build_access()
        menu = Gio.Menu()
        menu.append("Phone Access…", "app.access")
        menu.append("Start at Login", "app.login")
        menu.append("Quit", "app.quit")
        bar.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                                    tooltip_text="Main Menu"))
        view.add_top_bar(bar)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16,
                       margin_start=24, margin_end=24, margin_top=14, margin_bottom=22,
                       valign=Gtk.Align.CENTER)
        self.pages.add_titled(body, "calls", "Calls")
        self.pages.add_titled(self.sms, "messages", "Messages")
        view.set_content(Adw.Clamp(child=self.pages, maximum_size=560))
        self.hero = Gtk.Image(pixel_size=40, halign=Gtk.Align.CENTER)
        style = Gtk.CssProvider()
        style.load_from_string("""
            .call-icon { border-radius: 50%; background: alpha(currentColor, 0.12); }
            .dial-key { font-size: 1.35em; border-radius: 14px; min-height: 38px; }
            .dial-number { font-size: 1.35em; padding: 8px; }
            .dial-button { background: #177743; color: white; }
            .dial-button:hover { background: #126337; }
            .dial-button:disabled { background: alpha(currentColor, 0.08); color: @window_fg_color; }
        """)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.hero.set_size_request(84, 84)
        body.append(self.hero)
        labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        self.title = Gtk.Label(css_classes=["title-1"], ellipsize=Pango.EllipsizeMode.END,
                               max_width_chars=24)
        self.detail = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER,
                                css_classes=["dim-label"], max_width_chars=38)
        labels.append(self.title)
        labels.append(self.detail)
        body.append(labels)
        self.labels = labels
        self.dialer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        body.append(self.dialer)
        self.number = Gtk.Entry(placeholder_text="Phone number", xalign=0.5,
                                input_purpose=Gtk.InputPurpose.PHONE, css_classes=["dial-number"])
        self.number.update_property([Gtk.AccessibleProperty.LABEL], ["Phone number"])
        self.dialer.append(self.number)
        self.invalid = Gtk.Label(label="Use digits and an optional leading +", css_classes=["error", "caption"])
        self.dialer.append(self.invalid)
        self.pad = Gtk.Grid(column_homogeneous=True, row_homogeneous=True,
                            row_spacing=8, column_spacing=8)
        for i, key in enumerate("123456789+0⌫"):
            button = Gtk.Button(label=key, css_classes=["dial-key"], focus_on_click=False)
            if key == "⌫":
                button.set_icon_name("edit-clear-symbolic")
                button.set_tooltip_text("Backspace")
            button.connect("clicked", self.press_key, key)
            self.pad.attach(button, i % 3, i // 3, 1, 1)
        self.dialer.append(self.pad)
        self.dial = Gtk.Button(label="Call", css_classes=["pill", "dial-button"])
        self.dial.connect("clicked", lambda *_: self.command("Dial"))
        buttons = Gtk.Box(spacing=10, homogeneous=True)
        self.recent = Gtk.Button(label="Recent calls", css_classes=["pill"])
        self.recent.connect("clicked", self.show_history)
        buttons.append(self.recent)
        buttons.append(self.dial)
        self.dialer.append(buttons)
        self.number.connect("changed", self.update_number)
        self.number.connect("activate", lambda *_: self.command("Dial"))
        self.number.connect("map", lambda entry: entry.grab_focus_without_selecting())
        self.controls = Gtk.Box(spacing=12, homogeneous=True)
        self.hangup = Gtk.Button(css_classes=["destructive-action", "pill"])
        self.answer = Gtk.Button(css_classes=["suggested-action", "pill"])
        self.hangup.connect("clicked", lambda *_: self.command("Hangup"))
        self.answer.connect("clicked", lambda *_: self.command("Answer"))
        self.controls.append(self.hangup)
        self.controls.append(self.answer)
        body.append(self.controls)
        self.audio = Gtk.Button(label="Use computer audio", css_classes=["pill"])
        self.audio.connect("clicked", lambda *_: self.command("Activate"))
        body.append(self.audio)
        group = Adw.PreferencesGroup()
        body.append(group)
        self.rows = []
        for title, icon, panel in [("Phone", "bluetooth-symbolic", "bluetooth"),
                                   ("Speaker", "audio-volume-high-symbolic", "sound"),
                                   ("Microphone", "audio-input-microphone-symbolic", "sound")]:
            row = Adw.ActionRow(title=title, activatable=True, use_markup=False, subtitle_lines=1)
            row.add_prefix(Gtk.Image(icon_name=icon))
            row.add_suffix(Gtk.Image(icon_name="go-next-symbolic", css_classes=["dim-label"]))
            row.connect("activated", self.settings, panel)
            group.add(row)
            self.rows.append(row)
        body.append(Gtk.Label(label="Closing this window keeps call alerts on.",
                              css_classes=["dim-label", "caption"], wrap=True))
        self.window.connect("notify::is-active", self.update_audio)

    def build_access(self):
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        self.access = Adw.Dialog(title="Phone Access", child=view, content_width=420)
        action = Gio.SimpleAction.new("access", None)
        action.connect("activate", lambda *_: self.access.present(self.window))
        self.add_action(action)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_start=16,
                      margin_end=16, margin_top=10, margin_bottom=20)
        view.set_content(box)
        box.append(Gtk.Label(wrap=True, max_width_chars=42, xalign=0,
            label="Enable Phone calls for this computer on Android. On connection, the app requests Contact sharing and Message access. Approve the prompts on your phone."))
        group = Adw.PreferencesGroup()
        box.append(group)
        self.access_rows = []
        for title, button, callback in [
                ("Phone calls", "Bluetooth", lambda *_: self.settings(None, "bluetooth")),
                ("Contact sharing", "Request", self.fetch_contacts),
                ("Message access", "Request", self.sms.sync)]:
            row = Adw.ActionRow(title=title, use_markup=False)
            control = Gtk.Button(label=button, valign=Gtk.Align.CENTER)
            control.connect("clicked", callback)
            row.add_suffix(control)
            group.add(row)
            self.access_rows.append((row, control))
        self.previews = Adw.SwitchRow(title="SMS notification previews",
                                      subtitle="Show sender and text on this desktop")
        self.previews.connect("notify::active", self.toggle_previews)
        group.add(self.previews)
        box.append(Gtk.Label(label="If no prompt appears, enable access in the phone’s Bluetooth settings and press Request. SIM access can stay off.",
                             wrap=True, max_width_chars=42, css_classes=["dim-label", "caption"]))
        self.access_status()

    def toggle_previews(self, switch, *_):
        self.sms.previews = switch.get_active()
        if not self.sms.previews:
            self.withdraw_notification("sms")

    def access_status(self):
        self.access_rows[0][0].set_subtitle(self.phones[self.phone.get_object_path()][2]
                                             if self.phone else "Connect a phone")
        for (row, button), busy, ready in zip(self.access_rows[1:],
                (self.loading, self.sms.busy), (self.contacts is not None, self.sms.items is not None)):
            row.set_subtitle("Connect a phone" if not self.phone else "Connected" if ready else
                             "Requesting…" if busy else "Check access on Android")
            button.set_label("Refresh" if ready else "Request")
            button.set_sensitive(bool(self.phone) and not busy)
        self.previews.set_sensitive(bool(self.phone))

    def build_contacts(self):
        view = Adw.ToolbarView()
        self.picker = Adw.Dialog(title="Contacts", content_width=385, content_height=500, child=view)
        bar = Adw.HeaderBar()
        self.reload = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh contacts")
        self.reload.connect("clicked", self.fetch_contacts)
        bar.pack_start(self.reload)
        view.add_top_bar(bar)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_start=12,
                      margin_end=12, margin_bottom=12)
        view.set_content(box)
        self.search = Gtk.SearchEntry(placeholder_text="Search name or number")
        self.search.connect("changed", self.filter_contacts)
        self.search.connect("activate", self.choose_match)
        box.append(self.search)
        self.message = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, css_classes=["dim-label"])
        box.append(self.message)
        self.matches = Gtk.StringList.new([])
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", lambda _, item: item.set_child(
            Gtk.Label(xalign=0, margin_start=10, margin_end=10, margin_top=6, margin_bottom=6,
                      ellipsize=Pango.EllipsizeMode.END)))
        factory.connect("bind", lambda _, item: item.get_child().set_label(item.get_item().get_string()))
        self.results = Gtk.ListView(model=Gtk.SingleSelection(model=self.matches),
                                    factory=factory, single_click_activate=True, show_separators=True)
        self.results.connect("activate", self.pick_contact)
        box.append(Gtk.ScrolledWindow(child=self.results, vexpand=True))

    def show_contacts(self, *_):
        self.for_sms = self.pages.get_visible_child_name() == "messages"
        self.search.set_text("")
        self.picker.present(self.window)
        self.search.grab_focus()
        if self.contacts is None:
            self.fetch_contacts()
        else:
            self.filter_contacts()

    def fetch_contacts(self, *_):
        if self.loading or not self.phone:
            return
        phone = self.phone
        address = prop(phone.get_interface(GATEWAY), "Address")
        self.loading = True
        self.access_status()
        self.reload.set_sensitive(False)
        self.message.set_label("Reading contacts from your phone…")
        self.message.set_visible(True)

        def worker():
            try:
                contacts = load_contacts(address)
            except (OSError, GLib.Error):
                contacts = None
            GLib.idle_add(self.contacts_loaded, phone, contacts)

        threading.Thread(target=worker, daemon=True).start()

    def contacts_loaded(self, phone, contacts):
        if phone != self.phone:
            return
        self.loading = False
        self.reload.set_sensitive(True)
        self.contacts = contacts
        self.filter_contacts()
        self.sms.render()
        self.access_status()
        self.refresh()

    def filter_contacts(self, *_):
        if self.loading:
            return
        query = self.search.get_text().strip().casefold()
        digits = dial_number(query) or query
        rows = [f"{name}\n{number}" for name, number in self.contacts or []
                if query in name.casefold() or digits in number]
        self.matches.splice(0, self.matches.get_n_items(), rows)
        self.message.set_visible(not rows)
        if self.contacts is None:
            self.message.set_label("Enable Contact sharing in your phone’s Bluetooth settings, then refresh.")
        else:
            self.message.set_label("No matches" if self.contacts else "No phone numbers found")

    def choose_match(self, *_):
        index = self.results.get_model().get_selected()
        if not self.loading and index != Gtk.INVALID_LIST_POSITION:
            self.pick_contact(self.results, index)

    def pick_contact(self, _, index):
        self.picker.close()
        if self.dialer.get_visible() and not self.pending:
            number = self.matches.get_string(index).rsplit("\n", 1)[1]
            if self.for_sms:
                if self.sms.items is not None and self.sms.header.get_sensitive():
                    self.sms.open(number)
                else:
                    self.toast("Check Message access in Phone Access.")
            else:
                self.fill_number(number)

    def fill_number(self, number):
        self.number.set_text(number)
        self.number.set_position(-1)
        self.number.grab_focus_without_selecting()

    def show_history(self, *_):
        phone = self.phone
        if not phone or not self.dialer.is_sensitive():
            return
        address = prop(phone.get_interface(GATEWAY), "Address")
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        dialog = Adw.Dialog(title="Recent calls", child=view, content_width=410, content_height=530)
        status = Gtk.Label(label="Reading recent calls…", wrap=True, justify=Gtk.Justification.CENTER,
                           margin_start=20, margin_end=20)
        view.set_content(status)
        dialog.connect("closed", lambda d: d.set_child(None))
        dialog.present(self.window)

        def pick(row, number):
            dialog.close()
            if phone == self.phone and self.dialer.get_visible() and not self.pending:
                self.fill_number(number)

        def loaded(items):
            if phone != self.phone or self.window.get_visible_dialog() != dialog:
                return
            if not items:
                status.set_label("No recent calls" if items == [] else
                                 "Could not read recent calls. Check Contact sharing on Android and reopen Recent calls.")
                return
            rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, show_separators=True)
            directions = {"RECEIVED": "Incoming", "DIALED": "Outgoing", "MISSED": "Missed"}
            for name, number, kind, when in items:
                direction = directions.get(kind, "Call")
                title = contact_name(self.contacts, number) or name or number or "Unknown caller"
                detail = " · ".join(s for s in (direction, timestamp(when)) if s)
                if number and title != number:
                    detail += "\n" + number
                row = Adw.ActionRow(title=title, subtitle=detail, title_lines=1,
                                    use_markup=False, activatable=bool(number))
                icon = "call-" + direction.lower() + "-symbolic" if kind else "phone-symbolic"
                image = Gtk.Image(icon_name=icon)
                if kind == "MISSED":
                    image.add_css_class("error")
                row.add_prefix(image)
                if number:
                    row.add_suffix(Gtk.Image(icon_name="go-next-symbolic", tooltip_text="Use in dialer"))
                    row.connect("activated", pick, number)
                rows.append(row)
            view.set_content(Gtk.ScrolledWindow(child=rows))

        def worker():
            try:
                items = load_history(address)
            except (OSError, GLib.Error):
                items = None
            GLib.idle_add(loaded, items)

        threading.Thread(target=worker, daemon=True).start()

    def press_key(self, _, key):
        entry = self.number
        if key == "⌫":
            if entry.get_selection_bounds():
                entry.delete_selection()
            elif entry.get_position() > 0:
                entry.delete_text(entry.get_position() - 1, entry.get_position())
        else:
            entry.delete_selection()
            entry.set_position(entry.insert_text(key, entry.get_position()))
        entry.grab_focus_without_selecting()

    def update_number(self, *_):
        text = self.number.get_text()
        number = dial_number(text)
        self.invalid.set_visible(bool(text) and not number)
        self.dial.set_sensitive(bool(number))
        return number

    def settings(self, row, panel):
        try:
            subprocess.Popen(["gnome-control-center", panel])
        except OSError:
            self.toast("Could not open Settings.")

    def update_audio(self, *_):
        if self.window.is_active():
            self.rows[1].set_subtitle(audio_name("SINK"))
            self.rows[2].set_subtitle(audio_name("SOURCE"))

    def toast(self, message):
        self.overlay.add_toast(Adw.Toast(title=message))

    def connected(self, _, obj):
        gateway = obj.get_interface(GATEWAY)
        if not gateway:
            return
        # Each phone owns a second ObjectManager containing only its calls.
        calls = manager(obj.get_object_path())
        for signal in ("object-added", "object-removed", "interface-proxy-properties-changed"):
            calls.connect(signal, self.refresh)
        self.phones[obj.get_object_path()] = (obj, calls, phone_name(prop(gateway, "Address")))
        self.refresh()

    def disconnected(self, _, obj):
        self.phones.pop(obj.get_object_path(), None)
        self.refresh()

    def refresh(self, *_):
        choices = []
        for phone, calls, name in self.phones.values():
            for obj in calls.get_objects():
                call = obj.get_interface(CALL)
                state = prop(call, "State")
                if state in STATES:
                    choices.append((call, state, phone, name))
        if choices:
            call, state, phone, name = min(choices, key=lambda c: list(STATES).index(c[1]))
        else:
            call, state = None, ""
            phone, _, name = next(iter(self.phones.values()), (None, None, "Open Bluetooth settings"))
        self.rows[0].set_subtitle(name)
        audio = prop(phone.get_interface(TRANSPORT), "State") if phone else ""
        ringing = state in ("incoming", "waiting")
        if self.current != (call, state) or self.phone != phone:
            if call or self.phone != phone:
                dialog = self.window.get_visible_dialog()
                if dialog:
                    dialog.force_close()
                self.pages.set_visible_child_name("calls")
            if self.phone != phone:
                self.phone = phone
                self.contacts = None
                self.loading = False
                self.search.set_text("")
                self.matches.splice(0, self.matches.get_n_items(), [])
                self.previews.set_active(False)
                self.sms.connect_phone(prop(phone.get_interface(GATEWAY), "Address") if phone else None)
                self.fetch_contacts()
                self.access_status()
                self.number.set_text("")
            elif state == "dialing":
                self.number.set_text("")
            self.current = (call, state)
            self.token = uuid.uuid4().hex
            self.pending = None
            if ringing:
                self.notify_call(state)
            else:
                self.withdraw_notification("incoming")
        idle = bool(phone) and not call
        self.contacts_button.set_visible(idle)
        self.contacts_button.set_sensitive(not self.pending)
        if self.dialer.get_visible() and (not idle or self.pending):
            self.window.set_focus(None)
        self.hero.set_visible(not idle)
        self.labels.set_visible(not idle)
        self.dialer.set_visible(idle)
        self.dialer.set_sensitive(not self.pending)
        self.dial.set_label("Dialing…" if idle and self.pending else "Call")
        self.update_number()
        self.controls.set_visible(bool(call) and state != "held")
        self.answer.set_visible(ringing)
        self.answer.set_label("Hold & answer" if state == "waiting" else "Answer")
        self.hangup.set_label("Decline" if ringing else "End call")
        self.audio.set_visible(state == "active" and audio in ("idle", "error"))
        self.controls.set_sensitive(not self.pending)
        self.audio.set_sensitive(not self.pending)
        if call:
            icon = "call-incoming-symbolic" if ringing else "call-start-symbolic"
            number = prop(call, "LineIdentification")
            name = contact_name(self.contacts, number) or prop(call, "Name")
            title = name or number or "Unknown caller"
            detail = STATES[state]
            if state == "active":
                detail += " · " + ("Bluetooth audio connected" if audio == "active" else
                                   "Connecting audio…" if audio == "pending" else "Check audio on your phone")
            if name and number and name != number:
                detail = number + "\n" + detail
        elif phone:
            icon, title = "call-start-symbolic", "Ready for calls"
            detail = "You can answer incoming calls here or from a notification."
        elif self.gateways.get_name_owner():
            icon, title = "bluetooth-symbolic", "Connect your phone"
            detail = "Pair your Android in Bluetooth settings, then enable Phone calls for this computer on your phone."
        else:
            icon, title = "phone-symbolic", "Call service unavailable"
            detail = "Waiting for PipeWire Telephony. Check that WirePlumber is running."
        self.hero.set_from_icon_name(icon)
        self.hero.set_css_classes(["call-icon", "success" if phone else "accent"])
        self.title.set_label(title)
        self.detail.set_label(detail)

    def notify_call(self, state):
        note = Gio.Notification.new(STATES[state])
        note.set_body("Open Android Calls to see caller details.")
        note.set_priority(Gio.NotificationPriority.URGENT)
        target = GLib.Variant("s", self.token)
        note.add_button_with_target("Hold & answer" if state == "waiting" else "Answer",
                                    "app.answer", target)
        note.add_button_with_target("Decline", "app.decline", target)
        self.send_notification("incoming", note)

    def notification_action(self, action, target):
        if target.unpack() == self.token and self.current[1] in ("incoming", "waiting"):
            self.command("Answer" if action.get_name() == "answer" else "Hangup")

    def command(self, method):
        call, state = self.current
        if self.pending:
            return
        proxy = call
        args = None
        if method == "Dial":
            number = self.update_number()
            if call or not self.phone or not number:
                return
            proxy = self.phone.get_interface(GATEWAY)
            args = GLib.Variant("(s)", (number,))
        elif not call:
            return
        elif method == "Answer" and state == "waiting":
            proxy, method = self.phone.get_interface(GATEWAY), "HoldAndAnswer"
        elif method == "Activate":
            proxy = self.phone.get_interface(TRANSPORT)
        self.pending = self.token
        self.refresh()
        if method != "Hangup":
            self.window.present()
        proxy.call(method, args, Gio.DBusCallFlags.NO_AUTO_START, 6000, None,
                   self.completed, (self.token, method))

    def completed(self, proxy, result, request):
        token, method = request
        try:
            proxy.call_finish(result)
            if token == self.token and method == "Dial":
                self.number.set_text("")
        except GLib.Error:
            if token == self.token:
                self.window.present()
                self.toast("The phone didn’t confirm. Check the call on your phone.")
        if token == self.token:
            self.pending = None
            self.refresh()


if __name__ == "__main__":
    raise SystemExit(Calls().run([sys.argv[0]]))
