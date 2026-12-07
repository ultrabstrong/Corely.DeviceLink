# The Setup Protocol

What an app and a device say over Bluetooth while the device is in setup mode. The device advertises with the Nordic UART service (`6E400001-B5A3-F393-E0A9-E50E24DCCA9E`); the app writes to RX and listens on TX. Each message is one JSON object on one line ending in a newline; a phone may split it across writes and the device reassembles it. The device answers every message with one line:

```json
{"op": "<the op>", "ok": true, ...}
{"op": "<the op>", "ok": false, "error": "what was wrong"}
```

## Frozen messages

| `op` | The app sends | The device answers with |
|------|---------------|-------------------------|
| `hello` | nothing more | `mac`, `public_key`, `algorithm`, `fw`, `board`, `paired`, `settings_id` |
| `networks` | nothing more | `networks`: up to 12 found when setup mode began, strongest first, each `ssid`, `rssi` (dBm) and `open`; hidden networks, WiFi Direct ones (`DIRECT-`) and appliance hotspots (`[`) left out |
| `wifi` | `ssid` (1 to 32 characters), `password` (up to 63) | nothing more; held, not saved, until the device has reported with it |
| `device_url` | `url`, starting `https://` | nothing more; a trailing `/` is added when missing. The device takes only its product's own API hosts: the URL's host and port, compared without case, must be exactly one on its list, and a device with an empty list takes none |
| `connect` | nothing more | `online`: `step`, `reason`, `error`; the device goes online now while the phone stays connected |
| `status` | nothing more | `wifi`, `ip`, `paired`, `settings_id`, `last_report`, `online` |
| `check_in` | nothing more | `started`: whether a report began now; refused on a device that cannot report yet |
| `done` | nothing more | nothing more; the device leaves setup mode |
| `cancel` | nothing more | nothing more; the device drops what it was holding and leaves setup mode |

A product adds its own messages beside these (live readings, its settings document, its log). Setup is never refused for an old firmware: an old device is set up, gets online, and is then updated.

## Setup mode

Setup mode ends at `done` or `cancel`, after a minute with no message and no phone connected, after 3 minutes with no message while a phone stays connected (long enough to switch apps for a password, short enough that a connection the device never saw close cannot hold it open for long), and an app with its link open says something, `status` will do, every 20 seconds while it runs (`setup_timing_s` in the conformance cases), or after 10 minutes in all. Nothing is committed until it works: `wifi` and `device_url` are saved only once the device has reported with them.

## Security

Setup mode is the trust boundary. It starts only from a button held on the device, lasts a few minutes, and accepts the first phone that connects; nothing on the link proves who that phone is, and on a device without Bluetooth pairing the messages travel unencrypted (the device key does not: only its public half is sent). Two things narrow what a stranger in range could do: the WiFi and API address are held until a report has gone through with them, and a device takes no API address outside the hosts its product lists, so the list is never optional. A pass signed by the owner's account and encrypted Bluetooth are the next steps; until then, setup mode itself is what is trusted.
