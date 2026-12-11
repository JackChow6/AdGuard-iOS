# AdGuard iOS (clean-room implementation)

This repository is a native iOS reimplementation effort based on the supplied Android APK. Android DEX files and Android/Linux native libraries cannot be loaded directly by iOS; features must be reimplemented against Apple's APIs.

## Implemented in this phase

- Native SwiftUI control screen and Safari Content Blocker extension.
- Starter domain-blocking rules and App Group rule sharing.
- HTTPS filter import for hosts format and exact-domain Adblock rules.
- Basic exact-domain exceptions (`@@||domain^`) and domain-scoped cosmetic selectors (`domain##selector`) mapped to Safari Content Blocker actions.
- DNS domain-suffix matching and an in-app DNS-over-HTTPS diagnostic lookup.
- A system DNS configuration manager using Apple's `NEDNSSettingsManager`.

## Packet Tunnel development status

- Added a dedicated `PacketTunnel` app extension using `NEPacketTunnelProvider`, VPN configuration controls, and the requested `packet-tunnel-provider` entitlement.
- Implemented a DNS-only tunnel path for UDP/53 over basic IPv4 and IPv6 packets. It matches exact domain suffix rules extracted from the APK-bundled `filter_15.txt` and forwards permitted DNS messages to Cloudflare DNS-over-HTTPS.
- The tunnel routes only synthetic DNS resolver addresses. It does not route ordinary app traffic through the VPN and is not a full-device traffic proxy.
- Current limitations: DNS-over-TCP, IPv4 fragmentation, IPv6 extension headers, and DNS query names using compression are not handled. If DoH fails, the tunnel returns SERVFAIL rather than sending plaintext DNS.
- The original DNS rule file must be copied into `Sources/PacketTunnel/Resources` by the build workflows; the provider refuses to start if it is missing or no usable exact-domain rules are found.
- Apple must authorize the Network Extension entitlement in the provisioning/signing environment. Re-signing with a third-party signing tool cannot guarantee this entitlement.

## Current limitations

- Full AdGuard/uBlock syntax, advanced modifiers, scriptlets, redirects, procedural cosmetic rules, and complete exception precedence are not implemented.
- Safari Content Blocker only filters Safari traffic; it does not filter every app on the device.
- The APK contains network-layer rules using the `$network` modifier (ports and IP addresses), Android iptables assets, native Android libraries, and user scripts. These require separate iOS implementations; they cannot be copied directly into Safari rules.
- Bundle identifiers and App Group still use `com.example` placeholders and must be configured before device signing.
- The unsigned IPA workflow does not sign the app. An unsigned IPA is not directly installable on a normal iPhone.
- The in-app DoH lookup is diagnostic only, not a system DNS proxy.

See [docs/APK-REVERSE-ENGINEERING.md](docs/APK-REVERSE-ENGINEERING.md) for the verified APK inventory and porting assessment.

## Build

GitHub Actions uses macOS, XcodeGen, and Xcode to build the iOS app. The unsigned IPA workflow packages a device build for subsequent signing.

## Roadmap

1. Decode APK manifest/resources and map the original app's screens and permissions.
2. Add parser tests and validate generated Safari content-blocker JSON.
3. Model the APK's network/IP rules and evaluate supported Network Extension options.
4. Port compatible userscript behavior to a Safari Web Extension.
5. Configure signing, App Group, and a physical-device IPA.
