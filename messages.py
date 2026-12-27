"""GNOME SMS conversations for one connected Bluetooth phone."""
import threading
import uuid
from datetime import datetime

from gi.repository import Adw, Gio, GLib, Gtk, Pango
from phonebook import contact_name, dial_number
from sms import Mailbox


def timestamp(value):
    try:
        return datetime.strptime(value[:15], "%Y%m%dT%H%M%S").strftime("%d %b %Y, %H:%M")
    except ValueError:
        return ""


class Messages(Gtk.Box):
    def __init__(self, app):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=10,
                         margin_bottom=16, margin_start=16, margin_end=16)
        self.app = app
        self.box = None
        self.busy = False
        self.items = None
        self.peer = None
        self.notice = None
        self.drafts = {}
        self.previews = False
        self.top = Gtk.Box(spacing=8)
        self.append(self.top)
        self.search = Gtk.SearchEntry(placeholder_text="Search names, numbers or texts", hexpand=True)
        self.search.connect("search-changed", self.render)
        self.search.connect("activate", self.open_match)
        self.top.append(self.search)
        self.reload = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh messages")
        self.reload.connect("clicked", self.sync)
        self.top.append(self.reload)
        self.new = Gtk.Button(icon_name="chat-message-new-symbolic", tooltip_text="New text message",
                              css_classes=["suggested-action"])
        self.new.connect("clicked", lambda *_: self.open(""))
        self.top.append(self.new)

        self.header = Gtk.Box(spacing=8)
        self.append(self.header)
        back = Gtk.Button(icon_name="go-previous-symbolic", tooltip_text="All messages")
        back.connect("clicked", lambda *_: self.open(None))
        self.header.append(back)
        self.title = Gtk.Label(hexpand=True, ellipsize=Pango.EllipsizeMode.END,
                               css_classes=["heading"], xalign=0)
        self.header.append(self.title)
        self.recipient = Gtk.Entry(placeholder_text="Recipient number", hexpand=True,
                                   input_purpose=Gtk.InputPurpose.PHONE)
        self.recipient.connect("changed", self.validate)
        self.recipient.connect("activate", self.focus_message)
        self.header.append(self.recipient)
        self.status = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, css_classes=["dim-label"])
        self.append(self.status)
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"],
                                valign=Gtk.Align.START)
        self.scroll = Gtk.ScrolledWindow(child=self.list, vexpand=True, min_content_height=260,
                                        hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.append(self.scroll)
        self.composer = Gtk.Box(spacing=8)
        self.append(self.composer)
        self.text = Gtk.Entry(placeholder_text="Text message", hexpand=True)
        self.text.connect("changed", self.validate)
        self.text.connect("activate", self.confirm)
        self.composer.append(self.text)
        self.send = Gtk.Button(label="Send", css_classes=["suggested-action"])
        self.send.connect("clicked", self.confirm)
        self.composer.append(self.send)
        self.hint = Gtk.Label(wrap=True, css_classes=["caption", "dim-label"])
        self.append(self.hint)
        action = Gio.SimpleAction.new("reply", GLib.VariantType.new("s"))
        action.connect("activate", self.reply)
        app.add_action(action)
        GLib.timeout_add_seconds(25, self.poll)
        self.render()

    def connect_phone(self, address):
        if self.box and not self.busy:
            threading.Thread(target=self.box.close, daemon=True).start()
        self.box = Mailbox(address) if address else None
        self.items = self.peer = self.notice = None
        self.drafts.clear()
        self.set_editable(True)
        self.busy = self.previews = False
        self.app.withdraw_notification("sms")
        self.recipient.set_text("")
        self.text.set_text("")
        self.search.set_text("")
        self.render()
        if self.box:
            self.sync()

    def poll(self):
        if self.items is not None and not self.app.window.get_visible_dialog():
            self.sync()
        return True

    def sync(self, *_):
        if self.box:
            self.run("sync")

    def run(self, operation, *args):
        if not self.box or self.busy:
            return
        box = self.box
        self.busy = True
        self.reload.set_sensitive(False)
        if operation == "send":
            self.app.window.set_focus(None)
            self.set_editable(False)
        if self.items is None:
            self.render()
        self.validate()
        self.app.access_status()

        def worker():
            try:
                result = getattr(box, operation)(*args)
            except (GLib.Error, OSError, ValueError):
                result = None
                if operation == "sync":
                    box.close()
            GLib.idle_add(self.finish, box, operation, args, result)

        threading.Thread(target=worker, daemon=True).start()

    def finish(self, box, operation, args, result):
        if box is not self.box:
            threading.Thread(target=box.close, daemon=True).start()
            return
        self.busy = False
        self.reload.set_sensitive(True)
        self.set_editable(True)
        if operation == "sync":
            previous = self.items
            self.items = result
            if result is None:
                self.open(None)
                self.notice = None
                self.app.withdraw_notification("sms")
            elif previous is not None:
                known = {m.path for m in previous}
                new = next((m for m in result if m.incoming and m.path not in known), None)
                if new:
                    self.notify_sms(new)
            if previous != result or result is None:
                self.render()
        elif operation == "read":
            if result is None:
                self.app.toast("Could not open this SMS. Refresh and try again.")
            elif self.peer == args[0].address and self.app.pages.get_visible_child() is self:
                self.show_text(result)
        elif operation == "send":
            if result:
                self.text.set_text("")
                self.recipient.set_text("")
                self.open(args[0])
                self.app.toast("SMS transferred to phone. Check the phone for delivery.")
                self.sync()
            else:
                self.app.toast("Send unconfirmed. Check your phone before retrying.")
        self.validate()
        self.app.access_status()

    def set_editable(self, enabled):
        self.composer.set_sensitive(enabled)
        self.header.set_sensitive(enabled)

    def name(self, address):
        return contact_name(self.app.contacts, address) or address or "Unknown sender"

    def notify_sms(self, message):
        token = uuid.uuid4().hex
        self.notice = (token, message.address)
        action = GLib.Variant("s", token)
        note = Gio.Notification.new(self.name(message.address) if self.previews else "New SMS")
        note.set_body(message.preview[:100] if self.previews else "Open Messages to read it.")
        note.set_default_action_and_target("app.reply", action)
        note.add_button_with_target("Reply" if dial_number(message.address) else "Open", "app.reply", action)
        self.app.send_notification("sms", note)

    def reply(self, action, target):
        if not self.notice or target.unpack() != self.notice[0] or not self.header.get_sensitive():
            return
        self.app.window.present()
        self.app.pages.set_visible_child_name("messages")
        self.open(self.notice[1])

    def open_match(self, *_):
        # Apply the current query even if the delayed search signal has not fired.
        self.render()
        first = self.list.get_row_at_index(0)
        if first:
            first.activate()

    def focus_message(self, *_):
        if self.destination():
            self.text.grab_focus_without_selecting()
        else:
            self.app.toast("Enter a valid recipient number.")

    def open(self, address):
        if self.peer is not None:
            self.drafts[self.peer] = self.text.get_text()
        self.peer = address
        self.text.set_text(self.drafts.get(address, ""))
        self.render()
        if address == "":
            self.recipient.grab_focus()
        elif address:
            self.text.grab_focus()

    def render(self, *_):
        inbox = self.peer is None
        self.top.set_visible(inbox)
        self.header.set_visible(not inbox)
        self.recipient.set_visible(self.peer == "")
        self.title.set_visible(bool(self.peer))
        self.composer.set_visible(not inbox)
        self.hint.set_visible(not inbox)
        self.new.set_sensitive(self.items is not None)
        self.reload.set_sensitive(bool(self.box) and not self.busy)
        self.list.remove_all()
        self.validate()
        if self.items is None:
            self.status.set_visible(True)
            self.status.set_label("Connect your phone to use Messages." if not self.box else
                                  "Connecting to messages…" if self.busy else
                                  "Check Message access on Android, then press Refresh or open Phone Access.")
            return
        self.status.set_visible(False)
        query = self.search.get_text().strip().casefold()
        self.hint.set_label("Enter a number or choose Contacts." if not self.peer else
                            "Click a text to read it in full." if dial_number(self.peer) else
                            "This sender has no reply number.")
        if self.peer:
            name = self.name(self.peer)
            self.title.set_label(name if name == self.peer else f"{name} · {self.peer}")
        seen = set()
        for msg in self.items if inbox else reversed(self.items):
            if inbox:
                if msg.address in seen:
                    continue
                name = self.name(msg.address)
                if query not in f"{name} {msg.address} {msg.preview}".casefold():
                    continue
                seen.add(msg.address)
                heading = name
            elif self.peer and self.peer == msg.address:
                heading = self.name(msg.address) if msg.incoming else "You"
            else:
                continue
            preview = msg.preview or "Open to read SMS"
            if inbox and not msg.incoming:
                preview = "You · " + preview
            row = Adw.ActionRow(title=heading, subtitle=preview, use_markup=False, title_lines=1,
                                subtitle_lines=2 if inbox else 5, activatable=True)
            row.add_suffix(Gtk.Label(label=timestamp(msg.timestamp), css_classes=["caption","dim-label"]))
            row.connect("activated", self.select, msg)
            self.list.append(row)
        if inbox and not seen:
            self.status.set_label("No matches" if query else "No recent SMS messages")
            self.status.set_visible(True)
        if self.peer:
            GLib.idle_add(self.scroll_end)

    def scroll_end(self):
        adjust = self.scroll.get_vadjustment()
        adjust.set_value(adjust.get_upper())

    def select(self, row, msg):
        if self.peer is None:
            self.open(msg.address)
        elif self.busy:
            self.app.toast("Messages are updating. Try again in a moment.")
        else:
            self.run("read", msg)

    def show_text(self, body):
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        label = Gtk.Label(label=body, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                          selectable=True, xalign=0, valign=Gtk.Align.START, margin_start=16,
                          margin_end=16, margin_top=12, margin_bottom=12)
        view.set_content(Gtk.ScrolledWindow(child=label, hscrollbar_policy=Gtk.PolicyType.NEVER))
        dialog = Adw.Dialog(title="SMS", child=view, content_width=360, content_height=360)
        dialog.present(self.app.window)

    def destination(self):
        return dial_number(self.recipient.get_text() if self.peer == "" else self.peer or "")

    def validate(self, *_):
        self.send.set_sensitive(bool(not self.busy and self.items is not None and self.destination()
                                     and self.text.get_text().strip()))

    def confirm(self, *_):
        number, text, box = self.destination(), self.text.get_text(), self.box
        if not number or not text.strip() or self.busy or self.items is None:
            return
        dialog = Adw.AlertDialog(heading=f"Send SMS to {number}?", body="Your mobile plan’s SMS charges may apply.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("send", "Send SMS")
        dialog.set_close_response("cancel")
        dialog.set_default_response("send")
        dialog.set_response_appearance("send", Adw.ResponseAppearance.SUGGESTED)

        def respond(_, choice):
            if choice == "send" and box is self.box and number == self.destination() and text == self.text.get_text():
                self.run("send", number, text)

        dialog.connect("response", respond)
        dialog.present(self.app.window)
