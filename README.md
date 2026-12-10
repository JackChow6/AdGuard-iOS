# AdGuard iOS (clean-room implementation)

This repository is a native iOS reimplementation effort based on the feature categories identified in the supplied Android APK. Android DEX files and Android/Linux native libraries cannot be loaded directly by iOS; features must be reimplemented against Apple's APIs.

## Implemented in this phase

- Native SwiftUI control screen.
- Safari Content Blocker app extension target.
- Starter domain-blocking rules.
- App Group rule sharing between the app and extension.
- Import of HTTPS filter lists in hosts format and a limited subset of Adblock-style `||domain^` rules.
- Safari content-blocker reload request after a filter list is imported.
- A local DNS domain-suffix matching engine shared with the imported domain list.
- An in-app DNS-over-HTTPS lookup test using Cloudflare's JSON endpoint; matching domains are blocked locally before any upstream query.

## Current limitations

- The rule converter is intentionally conservative. It does **not** yet implement full AdGuard/uBlock syntax, cosmetic CSS rules, exception/allow rules, scriptlets, redirects, or advanced modifiers.
- Safari Content Blocker only filters Safari traffic. It does not provide device-wide filtering for other apps.
- The App Group identifier and bundle identifiers currently use the `com.example` placeholder. They must be replaced with identifiers owned by the developer account and the matching App Group capability must be enabled in the Apple Developer portal before signed device distribution.
- The GitHub Actions workflow currently builds an unsigned iOS Simulator app. It does not produce an installable iPhone IPA.
- The DNS-over-HTTPS feature is currently an in-app diagnostic/lookup flow only. It does not intercept or redirect system DNS requests and does not protect other apps yet.
- A DNS Proxy / Network Extension provider, DNS wire-format handling, DoT, and system-wide filtering are not implemented yet. Network Extension capabilities require Apple's supported entitlements and provisioning.

## Build

The GitHub Actions workflow uses macOS, XcodeGen, and Xcode to build the simulator target. Open the generated project in Xcode for local development.

## Roadmap

1. Improve filter parsing and rule validation; add tests and safe filter-list updates.
2. Add DNS filtering with configurable encrypted DNS upstreams.
3. Investigate Network Extension integration subject to Apple's entitlement requirements.
4. Configure signing and produce a device IPA once the developer's bundle IDs, App Group, and signing assets are available.
