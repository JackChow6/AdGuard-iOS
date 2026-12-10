import Foundation

struct BlockerRule: Codable {
    let trigger: Trigger
    let action: Action
    struct Trigger: Codable {
        let urlFilter: String
        let resourceType: [String]?
        enum CodingKeys: String, CodingKey { case urlFilter = "url-filter"; case resourceType = "resource-type" }
    }
    struct Action: Codable { let type: String }
}

struct RuleBuildResult {
    let rules: [BlockerRule]
    let acceptedDomains: Int
    let ignoredLines: Int
    let domains: Set<String>
}

enum RuleEngine {
    static let appGroup = "group.com.example.adguardios"
    static let starterDomains = [
        "doubleclick.net","googlesyndication.com","google-analytics.com","googletagmanager.com",
        "adservice.google.com","adnxs.com","adform.net","advertising.com","amazon-adsystem.com",
        "criteo.com","taboola.com","outbrain.com","scorecardresearch.com","hotjar.com","branch.io",
        "appsflyer.com","adjust.com","segment.io","mixpanel.com","clarity.ms","facebook.net",
        "connect.facebook.net","analytics.twitter.com","ads.yahoo.com","adroll.com","casalemedia.com",
        "openx.net","pubmatic.com","rubiconproject.com","smartadserver.com","teads.tv","yieldmo.com","zedo.com"
    ]

    static func build(from text: String) -> RuleBuildResult {
        var domains = Set<String>()
        var ignored = 0

        for raw in text.components(separatedBy: .newlines) {
            let line = raw.trimmingCharacters(in: .whitespacesAndNewlines)
            if line.isEmpty || line.hasPrefix("!") || line.hasPrefix("#") || line.hasPrefix("[") ||
                line.hasPrefix("@@") || line.contains("##") || line.contains("#@#") {
                ignored += 1
                continue
            }

            // Adblock-style exact domain rules only. Do not broaden path-specific
            // or wildcard rules into whole-domain blocks.
            if line.hasPrefix("||") {
                let body = String(line.dropFirst(2))
                guard let separator = body.firstIndex(of: "^") else {
                    ignored += 1
                    continue
                }
                let domain = String(body[..<separator])
                let suffix = String(body[body.index(after: separator)...])
                if !suffix.isEmpty && !suffix.hasPrefix("$") {
                    ignored += 1
                    continue
                }
                if isValidDomain(domain) {
                    domains.insert(domain.lowercased())
                } else {
                    ignored += 1
                }
                continue
            }

            // Hosts files may contain several hostnames on the same line.
            let fields = line.split(whereSeparator: { $0.isWhitespace }).map(String.init)
            if fields.count >= 2,
               ["0.0.0.0", "127.0.0.1", "::", "::1"].contains(fields[0]) {
                var acceptedOnLine = false
                for candidate in fields.dropFirst() {
                    if candidate.hasPrefix("#") { break }
                    let domain = candidate.lowercased().trimmingCharacters(in: CharacterSet(charactersIn: "."))
                    if isValidDomain(domain) {
                        domains.insert(domain)
                        acceptedOnLine = true
                    }
                }
                if !acceptedOnLine { ignored += 1 }
                continue
            }

            let domain = line.lowercased().trimmingCharacters(in: CharacterSet(charactersIn: "."))
            if isValidDomain(domain) {
                domains.insert(domain)
            } else {
                ignored += 1
            }
        }

        let limitedDomains = domains.sorted().prefix(45000)
        let rules = limitedDomains.map { domain in
            BlockerRule(
                trigger: .init(urlFilter: "(^|//|\\\\.)" + NSRegularExpression.escapedPattern(for: domain) + "([/:?#]|$)",
                               resourceType: ["image", "script", "style-sheet", "font", "media", "popup", "raw"]),
                action: .init(type: "block")
            )
        }
        return RuleBuildResult(rules: rules, acceptedDomains: rules.count, ignoredLines: ignored, domains: domains)
    }

    private static func isValidDomain(_ value: String) -> Bool {
        guard value.count <= 253, !value.isEmpty,
              !value.contains("*"), !value.contains("/"), !value.contains(":"),
              !value.contains("|"), !value.contains("^"), !value.contains("$") else {
            return false
        }
        let labels = value.split(separator: ".", omittingEmptySubsequences: false)
        return labels.count >= 2 && labels.allSatisfy { label in
            !label.isEmpty && label.count <= 63 &&
            label.first != "-" && label.last != "-" &&
            label.allSatisfy { $0.isLetter || $0.isNumber || $0 == "-" }
        }
    }

    static func write(_ rules: [BlockerRule]) throws {
        let data = try JSONEncoder().encode(rules)
        guard let folder = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: appGroup) else {
            throw NSError(domain: "AdGuard", code: 1, userInfo: [NSLocalizedDescriptionKey: "App Group 不可用；需配置有效签名与 App Group。"])
        }
        try data.write(to: folder.appendingPathComponent("rules.json"), options: .atomic)
    }

    static func starterRules() -> [BlockerRule] {
        build(from: starterDomains.joined(separator: "\n")).rules
    }
}