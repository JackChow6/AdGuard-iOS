# AdGuard iOS (clean-room implementation)

This repository is a native iOS reimplementation effort based on the feature categories identified in the supplied Android APK. Android DEX files and Android/Linux native libraries cannot be loaded directly by iOS; features must be reimplemented against Apple's APIs.

## Implemented in this phase

- Native SwiftUI control screen.
- Safari Content Blocker app extension target.
- Starter domain-blocking rules.
- App Group rule sharing between the app and extension.
- Import of HTTPS filter lists in hosts format (including multiple hostnames per hosts line) and exact-domain Adblock-style `||domain^` rules with conservative validation.
- Safari content-blocker reload request after a filter list is imported.
- A local DNS domain-suffix matching engine shared with the imported domain list.\n- A bounded DNS wire-format parser for standard single-question queries and a NOERROR/NODATA response builder for blocked names.\n- A system DNS configuration manager using Apple's `NEDNSSettingsManager` and a public AdGuard DNS-over-HTTPS endpoint; the user must enable the installed configuration in iOS Settings.
- An in-app DNS-over-HTTPS lookup test using Cloudflare's JSON endpoint; matching domains are blocked locally before any upstream query.

## Current limitations

- The rule converter is intentionally conservative. It does **not** yet implement full AdGuard/uBlock syntax, cosmetic CSS rules, exception/allow rules, scriptlets, redirects, or advanced modifiers.
- Safari Content Blocker only filters Safari traffic. It does not provide device-wide filtering for other apps.
- The App Group identifier and bundle identifiers currently use the `com.example` placeholder. They must be replaced with identifiers owned by the developer account and the matching App Group capability must be enabled in the Apple Developer portal before signed device distribution.
- The GitHub Actions workflow currently builds an unsigned iOS Simulator app. It does not produce an installable iPhone IPA.
- The DNS-over-HTTPS feature is currently an in-app diagnostic/lookup flow only. It does not intercept or redirect system DNS requests and does not protect other apps yet.
- A working system-wide DNS provider, DNS-over-TLS (DoT), and device-wide filtering are not implemented yet. The DNS wire-format helper is only a protocol core; it is not connected to live network flows. Apple documents iOS DNS Proxy providers as limited to supervised devices (or per-app managed deployments on iOS 16+), so this is not a general solution for an ordinary unmanaged iPhone. A broader consumer deployment needs a separately evaluated Network Extension design, entitlements, provisioning, and on-device testing.

## Build

The GitHub Actions workflow uses macOS, XcodeGen, and Xcode to build the simulator target. Open the generated project in Xcode for local development.

## Roadmap

1. Improve filter parsing and rule validation; add tests and safe filter-list updates.
2. Add DNS filtering with configurable encrypted DNS upstreams.
3. Investigate Network Extension integration subject to Apple's entitlement requirements.
4. Configure signing and produce a device IPA once the developer's bundle IDs, App Group, and signing assets are available.
