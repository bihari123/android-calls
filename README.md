# Android Calls

Android Calls was developed on **Debian 13 (Trixie) with the GNOME desktop environment**.

Make and answer calls from your computer using an Android phone connected over Bluetooth. Your phone handles the cellular call. PipeWire routes audio through the computer’s speaker and microphone.

## Call screenshots

| Make a call | Receive a call |
| :---: | :---: |
| <img src="docs/make-call.png" width="315" alt="Dialer with a number entered and the green Call button enabled"> | <img src="docs/incoming-call.png" width="315" alt="Incoming call showing a saved contact name and number above Decline and Answer"> |
| Enter a number or choose **Contacts**, then press **Call**. | Choose **Answer** to pick up or **Decline** to reject the call. |

| Outgoing call | Connected call |
| :---: | :---: |
| <img src="docs/outgoing-call.png" width="315" alt="Calling screen with the dialed number and End call button"> | <img src="docs/active-call.png" width="315" alt="In call with Bluetooth audio connected, headphones and USB microphone selected"> |
| Press **End call** to cancel while the phone is ringing. | Check the speaker and microphone, then press **End call** when finished. |

### Answer from a GNOME notification

You can answer or decline while the window is closed. The notification hides caller details.

<img src="docs/incoming-notification.png" width="530" alt="GNOME incoming call notification with Answer and Decline actions">

The screenshots show simulated calls with fictional numbers. See the [idle dialer](docs/dialer.png) or open the manual for contact search, call waiting and audio controls.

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

**Contact sharing** is optional. SIM access and message access are unnecessary. When the phone connects, the app requests names and numbers over Bluetooth for caller identification. It removes the temporary transfer file after reading it and keeps the list in memory until the phone disconnects or the app quits.

The call window shows the saved name above the number when there is a unique match. The number may appear first while contacts load. Use **Contacts → Refresh** after editing contacts on your phone. Incoming notifications omit caller details.

## Test

From a graphical session, run the integration test with the system Python.

```sh
/usr/bin/python3 test_calls.py
```

The test opens a GTK window and uses a private D-Bus session with a simulated phone and fictional contacts. It does not place real calls or verify hardware audio.
