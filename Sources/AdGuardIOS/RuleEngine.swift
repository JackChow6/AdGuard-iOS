import Foundation

struct BlockerRule: Codable {
    let trigger: Trigger
    let action: Action

    struct Trigger: Codable {
        let urlFilter: String
        let resourceType: [String]?
        let ifDomain: [String]?

        enum CodingKeys: String, CodingKey {
            case urlFilter = "url-filter"
            case resourceType = "resource-type"
            case ifDomain = "if-domain"
        }
    }

    struct Action: Codable {
        let type: String
        let selector: String?
    }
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
        var exceptions = Set<String>()
        var cosmeticRules: [(domain: String, selector: String)] = []
        var ignored = 0

        for raw in text.components(separatedBy: .newlines) {
            let line = raw.trimmingCharacters(in: .whitespacesAndNewlines)
            if line.isEmpty || line.hasPrefix("!") || line.hasPrefix("#") || line.hasPrefix("[") {
                continue
            }

            // Support simple domain-scoped cosmetic rules. Safari's content blocker
            // supports CSS hiding, but not arbitrary scriptlets or procedural selectors.
            if let marker = line.range(of: "##"), !line.hasPrefix("##") {
                let domainPart = String(line[..<marker.lowerBound])
                let selector = String(line[marker.upperBound...]).trimmingCharacters(in: .whitespaces)
                let domain = domainPart.lowercased().trimmingCharacters(in: CharacterSet(charactersIn: "."))
                if isValidDomain(domain), isSafeCSSSelector(selector) {
                    cosmeticRules.append((domain, selector))
                } else {
                    ignored += 1
                }
                continue
            }

            // A simple exception is represented by Safari's ignore-previous-rules
            // action. It only cancels earlier matching content-blocker rules.
            if line.hasPrefix("@@||") {
                let body = String(line.dropFirst(4))
                guard let separator = body.firstIndex(of: "^") else {
                    ignored += 1
                    continue
                }
                let domain = String(body[..<separator]).lowercased()
                let suffix = String(body[body.index(after: separator)...])
                if suffix.isEmpty && isValidDomain(domain) {
                    exceptions.insert(domain)
                } else {
                    ignored += 1
                }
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
                if suffix.isEmpty && isValidDomain(domain) {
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
        let resourceTypes = ["image", "script", "style-sheet", "font", "media", "popup", "raw"]
        var rules = limitedDomains.map { domain in
            BlockerRule(
                trigger: .init(
                    urlFilter: "(^|//|\\.)" + NSRegularExpression.escapedPattern(for: domain) + "([/:?#]|$)",
                    resourceType: resourceTypes,
                    ifDomain: nil
                ),
                action: .init(type: "block", selector: nil)
            )
        }

        // Keep exceptions after blocking rules so ignore-previous-rules can cancel
        // matching earlier rules. Safari does not provide full AdGuard precedence.
        rules += exceptions.sorted().map { domain in
            BlockerRule(
                trigger: .init(
                    urlFilter: "(^|//|\\.)" + NSRegularExpression.escapedPattern(for: domain) + "([/:?#]|$)",
                    resourceType: resourceTypes,
                    ifDomain: nil
                ),
                action: .init(type: "ignore-previous-rules", selector: nil)
            )
        }

        rules += cosmeticRules.prefix(5000).map { item in
            BlockerRule(
                trigger: .init(urlFilter: ".*", resourceType: nil, ifDomain: [item.domain]),
                action: .init(type: "css-display-none", selector: item.selector)
            )
        }

        return RuleBuildResult(
            rules: rules,
            acceptedDomains: domains.count + exceptions.count + cosmeticRules.count,
            ignoredLines: ignored,
            domains: domains
        )
    }

    private static func isSafeCSSSelector(_ selector: String) -> Bool {
        guard !selector.isEmpty, selector.count <= 1000,
              !selector.contains("\n"), !selector.contains("\r"),
              !selector.contains("{"), !selector.contains("}") else { return false }
        return true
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

    /// Always persist rules inside the app's own sandbox. If App Group is authorized,
    /// also mirror them there; Safari extension intentionally uses its bundled list
    /// when App Group sharing is unavailable.
    static func write(_ rules: [BlockerRule]) throws {
        let data = try JSONEncoder().encode(rules)
        let documents = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        try data.write(to: documents.appendingPathComponent("rules.json"), options: .atomic)
        if let shared = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: appGroup) {
            try data.write(to: shared.appendingPathComponent("rules.json"), options: .atomic)
        }
    }

    static func starterRules() -> [BlockerRule] {
        build(from: starterDomains.joined(separator: "\n")).rules
    }
}
