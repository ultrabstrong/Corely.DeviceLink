# Dart

The app side, `corely_device_link`, with no dependencies of its own. It is a git dependency pinned to a release tag:

```yaml
dependencies:
  corely_device_link:
    git:
      url: https://github.com/ultrabstrong/Corely.DeviceLink.git
      path: dart
      ref: Corely.DeviceLink.Dart-v<version>
```

| Type | Holds |
|------|-------|
| `SetupLink` | what the app's Bluetooth layer implements: send a line, the lines that come back, close |
| `LineAssembler` | joins Bluetooth writes into lines |
| `SetupClient` | the frozen messages (`hello`, `networks`, `wifi`, `deviceUrl`, `connect`, `status`, `checkIn`, `done`, `cancel`), `request` and `ask` for a product's own |
| `SetupException`, `SetupFailure` | why a message failed: unreachable, refused, silent, closed, bad reply |
| `Hello`, `WifiNetwork`, `OnlineStep`, `SetupStatus` | the frozen answers |
| `versionNumber`, `compareVersions`, `isBelow`, `Versions` | version numbers and the versions endpoint |

```dart
final client = SetupClient(link);
final hello = await client.hello();
if (isBelow(hello.fw, versions.minimumFirmwareForApp)) offerUpdate();
final reading = await client.ask('reading', const {}, (r) => r['reading']);
```
