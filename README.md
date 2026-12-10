# AdGuard iOS Reimplementation — Starter

This is a clean-room SwiftUI starter based on a structural inventory of the supplied Android APK. It is not an APK-to-IPA converter and does not include AdGuard proprietary source code.

## APK inventory observed
- DEX: `classes.dex`, `classes2.dex`
- Native libraries under `lib/armeabi-v7a/`: `libadguard-core.so`, `libadguard-dns.so`, `libio_utils.so`, `libsentry-android.so`, `libsentry.so`
- Bundled filter assets under `assets/filters/` and `assets/dns_filters/`
- Bundled proxy helper assets for multiple CPU architectures

Android DEX bytecode and Android/Linux `.so` libraries cannot be linked into an iOS app. Equivalent functionality must be implemented or ported to iOS-compatible code.

## Included
- SwiftUI app shell
- Feature status dashboard
- XcodeGen project specification
- GitHub Actions macOS simulator build workflow

## Not yet implemented
- Safari Content Blocker extension
- DNS proxy / DoH / DoT / DNSCrypt engine
- System-wide VPN filtering via NetworkExtension
- Filter list downloading, parsing, updating, and rule evaluation
- Account login, subscription, and synchronization

Network Extension functionality requires the appropriate Apple entitlements and provisioning. The workflow below creates a simulator build artifact, not a signed device-installable IPA.

## Build
Install Xcode and XcodeGen, then run:

```sh
xcodegen generate
xcodebuild -project AdGuardIOS.xcodeproj -scheme AdGuardIOS -sdk iphonesimulator -configuration Debug -derivedDataPath build CODE_SIGNING_ALLOWED=NO build
```
