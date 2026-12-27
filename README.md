# Android Calls

Make and answer calls on a GNOME desktop using an Android phone connected over Bluetooth. Your phone handles the cellular call. PipeWire routes audio through the computer’s speaker and microphone.

<img src="docs/dialer.png" width="300" alt="Android Calls dialer with the Contacts button, keypad and audio device settings">

- Answer or decline incoming calls from the app or a desktop notification.
- Dial a number, paste it from the clipboard, or search contacts by name or number.
- End calls, answer a waiting call, or switch call audio to the computer.

[Illustrated user manual (PDF)](docs/Android-Calls-User-Manual.pdf) · [Offline manual (HTML)](docs/Android-Calls-User-Manual.html)

Download the HTML file and open it in a browser to enlarge screenshots. All examples use fictional contacts.

## Set up on Debian 13 with GNOME

The app uses the PipeWire Telephony session service and the Bluetooth Hands-Free Profile. The phone must support Bluetooth calls. Contacts also require the Phone Book Access Profile.

Install the desktop dependencies if needed.

```sh
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 \
  bluez bluez-obexd pipewire-audio libspa-0.2-bluetooth wireplumber \
  gnome-control-center desktop-file-utils
```

Run the following from the repository directory to install the GNOME launcher for your account and open the app. Keep the checkout in place, or repeat this step after moving it.

```sh
desktop-file-install --dir="${XDG_DATA_HOME:-$HOME/.local/share}/applications" \
  --set-key=Exec --set-value="/usr/bin/python3 \"$PWD/calls.py\"" \
  io.github.kyoroto.AndroidCalls.desktop
/usr/bin/python3 calls.py
```

1. Pair the phone in **Settings → Bluetooth**. On Android, enable **Phone calls** for the paired computer.
2. Wait for the keypad. Enter a number or choose **Contacts**, check the digits, then press **Call**.
3. Click **Speaker** or **Microphone** to adjust GNOME sound settings.

Closing the window keeps alerts running. Use **Quit** or **Ctrl+Q** to stop them. Choose **Start at Login** in the menu to start in the background when you sign in.

## Privacy

**Contact sharing** is optional. SIM access and message access are unnecessary. Opening Contacts requests names and numbers over Bluetooth. The app removes the temporary transfer file after reading it and keeps the list in memory until the phone disconnects or the app quits. Incoming notifications omit caller details.

## Test

From a graphical session, run the integration test with the system Python.

```sh
/usr/bin/python3 test_calls.py
```

The test opens a GTK window and uses a private D-Bus session with a simulated phone and fictional contacts. It does not place real calls or verify hardware audio.
