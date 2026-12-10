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
            var line = raw.trimmingCharacters(in: .whitespacesAndNewlines)
            if line.isEmpty || line.hasPrefix("!") || line.hasPrefix("#") || line.hasPrefix("[") ||
                line.hasPrefix("@@") || line.contains("##") || line.contains("#@#") {
                ignored += 1; continue
            }
            if line.hasPrefix("||") {
                line.removeFirst(2)
                if let end = line.firstIndex(where: { $0 == "^" || $0 == "/" || $0 == "$" }) {
                    line = String(line[..<end])
                }
            } else if line.contains(where: { $0.isWhitespace }) {
                let parts = line.split(whereSeparator: { $0.isWhitespace })
                guard parts.count >= 2,
                      ["0.0.0.0","127.0.0.1","::","::1"].contains(String(parts[0])) else {
                    ignored += 1; continue
                }
                line = String(parts[1])
            }
            line = line.lowercased().trimmingCharacters(in: CharacterSet(charactersIn: "."))
            let labels = line.split(separator: ".")
            guard labels.count >= 2, !line.contains("*"), !line.contains("/"), !line.contains(":"),
                  labels.allSatisfy({ !$0.isEmpty && $0.allSatisfy { $0.isLetter || $0.isNumber || $0 == "-" } }) else {
                ignored += 1; continue
            }
            domains.insert(line)
        }
        let limitedDomains = domains.sorted().prefix(45000)
        let rules = limitedDomains.map { domain in
            BlockerRule(
                trigger: .init(urlFilter: "(^|//|\\.)" + NSRegularExpression.escapedPattern(for: domain) + "([/:?#]|$)",
                               resourceType: ["image","script","style-sheet","font","media","popup","raw"]),
                action: .init(type: "block")
            )
        }
        return RuleBuildResult(rules: rules, acceptedDomains: rules.count, ignoredLines: ignored, domains: domains)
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