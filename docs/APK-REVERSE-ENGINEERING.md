# Android APK analysis and iOS porting notes

This note records facts verified from the user-supplied `base.apk`. It is an implementation inventory, not a claim that the iOS app is feature-equivalent.

## Verified APK contents

- `classes.dex`: 8,414,020 bytes.
- `AndroidManifest.xml`: 35,852 bytes (binary Android XML; package metadata has not yet been decoded).
- Native libraries present under `lib/armeabi-v7a/`: `libadguard-core.so`, `libadguard-dns.so`, `libio_utils.so`, `libsentry-android.so`, and `libsentry.so`.
- Proxy initialization assets exist for arm64-v8a, armeabi-v7a, armeabi, mips, mips64, x86, and x86_64.
- `assets/iptables` and `assets/ip6tables` are bundled.
- The same 141,078-byte rule file is duplicated at `assets/filters/filter_2.txt`, `filter_3.txt`, `filter_4.txt`, `filter_11.txt`, and `assets/dns_filters/filter_15.txt`; all five copies have SHA-256 `7b7b4e47f5dfe23ab7790243e18be8f9f265ff867e2cb716e32dc9580bedec0f`.
- The inspected rule file contains network-level entries such as `*:port$network` and IP-address entries with the `$network` modifier. These are not ordinary DNS domain blocklists.
- Bundled user-script metadata and source files include AdGuard Extra 1.0.24 and Disable AMP 1.0.4.

## iOS porting implications

| Android component | iOS assessment |
|---|---|
| DEX / Android UI | Cannot be loaded by iOS; UI and application logic need a native reimplementation. |
| Android/Linux `.so` libraries | Cannot be loaded as Android binaries. Any reusable algorithms need source-level porting or a compatible rebuild from source. |
| iptables / ip6tables | Not available to ordinary iOS apps. There is no direct command-level port. |
| `$network` rules for ports and IPs | Safari Content Blocker cannot enforce arbitrary device-wide network-layer rules. A supported Network Extension design and entitlements would need separate evaluation. |
| Domain blocking | Safari Content Blocker can cover Safari. A general device-wide solution is constrained by Apple's Network Extension APIs and entitlement/distribution requirements. |
| User scripts | Safari Content Blocker does not execute arbitrary userscripts. Equivalent functionality needs a Safari Web Extension or another supported implementation, and each script must be reviewed for API compatibility. |

## Work completed in this repository

- Native SwiftUI app and Safari Content Blocker extension scaffold.
- Starter domain filtering and hosts/simple `||domain^` import.
- Basic `@@||domain^` exception conversion using Safari's `ignore-previous-rules` action.
- Basic domain-scoped `domain##selector` cosmetic-rule conversion using Safari's `css-display-none` action.
- DNS-over-HTTPS diagnostic lookup and a local domain matcher.

## Known gaps

- Full AdGuard/uBlock rule syntax, modifiers, scriptlets, redirects, CSP rules, procedural cosmetic rules, and advanced exception precedence are not implemented.
- The APK's network/IP rule file is not yet converted; its semantics need to be modelled separately and cannot simply be copied into Safari rules.
- AdGuard Extra is not ported. Its userscript source is not automatically compatible with Safari's extension environment.
- The current project still uses placeholder `com.example` bundle identifiers and App Group. Device signing and App Group capability setup remain necessary.
- The unsigned IPA workflow can package an app for later signing, but an unsigned IPA is not directly installable on a normal iPhone.

## Next engineering steps

1. Decode the APK manifest/resources to identify exact package metadata, activities, permissions, and feature entry points.
2. Build a semantic inventory of the APK's network rules (ports, IP ranges, protocol modifiers) without misrepresenting them as DNS rules.
3. Add parser tests for supported Adblock syntax and Safari Content Blocker JSON validation.
4. Evaluate the Network Extension route and its entitlement requirements before promising device-wide filtering.
5. Reimplement compatible user-script behavior as a Safari Web Extension where technically and legally appropriate.
6. Replace placeholder identifiers, configure signing, and verify the IPA on a physical device.

## Additional feature areas found in the APK resources and DEX strings

The APK resource table includes dedicated screens or layouts for:

- Main dashboard and onboarding.
- HTTPS filtering and CA-certificate status/installation.
- DNS filtering, DNS providers, custom DNS, and DNS filter details.
- Custom filters, filter details, filter search, user filters, and whitelist management.
- Filtering log and individual log details.
- App management and per-app firewall settings.
- Outbound proxy configuration.
- Stealth mode, protection level, automation, and battery settings.
- Userscripts, assistant, updates, licensing/activation, and support/about screens.

DEX strings also contain references to TPROXY rules, IPv6 proxy initialization, certificate generation, DNS proxy startup, filter subscriptions, and application-level filtering. These findings indicate the original Android app has a much broader surface than a simple DNS blocker.

## Priority mapping for the iOS rebuild

1. **Safari ad/content filtering:** continue the native Safari Content Blocker and Safari Web Extension implementation.
2. **Encrypted DNS:** retain the current diagnostic/configuration UI, but do not label it as custom-rule device-wide filtering.
3. **HTTPS filtering / certificate interception:** treat as a separate feasibility study. iOS app sandboxing and platform trust restrictions prevent a direct port of Android's certificate interception model.
4. **Per-app firewall and TPROXY:** no direct equivalent for an ordinary iOS app; investigate only supported Network Extension configurations and their entitlements.
5. **Outbound proxy:** evaluate supported system VPN/packet-tunnel APIs; do not assume an app can transparently proxy all device traffic.
6. **Userscripts:** implement only compatible scripts through a Safari Web Extension. The APK's bundled scripts are not copied into the iOS app as executable code.

The exact Android package name, version, permissions, and activity manifest still require decoding the binary `AndroidManifest.xml` and resource table. The layout names and DEX strings above are verified clues, not a complete manifest reconstruction.
