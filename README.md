# Android Calls

Android Calls was developed on **Debian 13 (Trixie) with the GNOME desktop environment**.

Make and answer calls, review recent calls and exchange SMS from your computer over Bluetooth. Your Android phone handles the mobile connection. PipeWire routes call audio through the computer’s speaker and microphone.

## Phone access and permissions

Pair your phone in **GNOME Settings → Bluetooth**. On Android, open the paired computer’s Bluetooth settings. The exact switch names vary by phone.

| Permission | When to enable it | What it does |
| --- | --- | --- |
| **Phone calls** or **Calls** | Required | Connects the phone to PipeWire via the Hands-Free Profile (HFP). This connection triggers the other requests. |
| **Contact sharing** | Required for saved names and recent calls | Shares contacts and, on supported phones, call history via the Phone Book Access Profile (PBAP). |
| **Message access** or **Text messages** | Required for SMS | Allows the computer to read and send SMS using the Message Access Profile (MAP). Leave it off for calls only. |
| **SIM access** | Leave off | The phone uses its own mobile service. No direct SIM access is needed. |
| **GNOME notifications** | Optional | Enable banners for Android Calls in GNOME Settings → Notifications for incoming call and SMS alerts. |

When the phone connects or the app starts with a connected phone, Android Calls requests contacts and messages automatically. **Approve the prompts on Android.** Only grant access to computers you trust. Android may remember a previous decision and skip the prompt.

Open **☰ → Phone Access** to check each connection. Use **Bluetooth** to pair or reconnect. Press **Request** beside a missing permission to try again, or **Refresh** to reload an authorized service. If Android does not prompt, enable the corresponding switch on the phone, then retry. Reconnect Bluetooth if necessary.

## Recent calls

Open **Calls → Recent calls** to read the phone’s latest incoming, outgoing and missed calls. The app requests up to 100 entries each time you open the list. Some phones share fewer entries or only share contacts.

Select a row to put its number in the dialer. Check the number, then press **Call** or **Enter** to dial. Entries without a number are view-only.

<img src="docs/recent-calls.png" width="350" alt="Fictional recent calls with caller names, numbers, dates and times. Missed calls have a red icon.">

## Messages

| Phone Access | SMS conversations |
| :---: | :---: |
| <img src="docs/phone-access.png" width="320" alt="Phone Access controls for Bluetooth, contacts, messages and SMS notification previews"> | <img src="docs/sms.png" width="320" alt="Fictional SMS conversations with search, refresh and compose controls"> |

- In **Messages**, search recent previews, names or numbers. Open a conversation and click a text to fetch the full SMS.
- Choose **New text message** and enter a number, or select **Contacts** while on the Messages tab. Type your text, click **Send**, check the recipient, then confirm **Send SMS**. Carrier charges may apply.
- **Reply** on a desktop alert opens the conversation. A notification never sends anything by itself. Some business senders have no reply number.
- The app checks for new texts about every 25 seconds. It shows SMS from the latest 100 entries in each of the inbox and sent folders. MMS and RCS are outside this view.
- A successful transfer means the phone accepted the request. Check the handset for delivery or SIM selection, especially before retrying an unconfirmed send.

## Using Enter

Both **Enter** and **numpad Enter** work in these fields.

| Field | What Enter does |
| --- | --- |
| Phone number | Calls the number shown. |
| Contacts search | Selects the highlighted contact. In Calls, review the number and press Enter again to dial. |
| Messages search | Opens the first matching conversation. |
| SMS recipient | Moves to the message field when the number is valid. |
| Text message | Opens a confirmation. Check the number, then press Enter to send or Esc to cancel. |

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

The app uses PipeWire Telephony for calls and BlueZ OBEX for contacts, call history and SMS.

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

Contacts, recent SMS previews and drafts stay in memory until the phone disconnects or the app quits. Closing the window keeps the app running. The app fetches call history only when you open **Recent calls** and discards the list when you dismiss it. Contact, call history and SMS transfers use temporary files in your private runtime directory and remove them after transfer.

SMS notification previews are off by default. **Phone Access → SMS notification previews** shows the sender and a text excerpt in desktop alerts for this connection. Anyone who can see your screen may see the text, including verification codes.

The call window shows the saved name above the number when there is a unique match. The number may appear first while contacts load. Use **Contacts → Refresh** after editing contacts on your phone. Incoming notifications omit caller details.

## Test

From a graphical session, run the integration test with the system Python.

```sh
/usr/bin/python3 test_calls.py
```

The test opens a GTK window and uses a private D-Bus session with a simulated phone, contacts and SMS. It never places calls or sends real messages. Hardware audio and carrier delivery require a live test.
