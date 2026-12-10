import Foundation

struct DNSLookupResult {
    enum Verdict {
        case blocked
        case resolved([String])
        case noAnswer
    }
    let hostname: String
    let verdict: Verdict
    let resolver: String
}

private struct DoHJSONResponse: Decodable {
    struct Answer: Decodable {
        let data: String
        let type: Int
    }
    let Status: Int
    let Answer: [Answer]?
}

/// Domain suffix matcher shared by the app's DNS diagnostics and the future DNS proxy provider.
enum DNSFilterEngine {
    static let appGroup = "group.com.example.adguardios"

    static func normalizedHost(_ input: String) -> String? {
        let host = input.trimmingCharacters(in: .whitespacesAndNewlines)
            .lowercased()
            .trimmingCharacters(in: CharacterSet(charactersIn: "."))
        guard !host.isEmpty, host.count <= 253, !host.contains("/") else { return nil }
        let labels = host.split(separator: ".")
        guard labels.count >= 2, labels.allSatisfy({ label in
            !label.isEmpty && label.count <= 63 &&
            label.first != "-" && label.last != "-" &&
            label.allSatisfy { $0.isLetter || $0.isNumber || $0 == "-" }
        }) else { return nil }
        return host
    }

    static func blockedDomains() -> Set<String> {
        if let folder = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: appGroup),
           let data = try? Data(contentsOf: folder.appendingPathComponent("dns-domains.json")),
           let domains = try? JSONDecoder().decode([String].self, from: data) {
            return Set(domains)
        }
        return Set(RuleEngine.starterDomains)
    }

    static func isBlocked(_ hostname: String, domains: Set<String> = blockedDomains()) -> Bool {
        guard let host = normalizedHost(hostname) else { return false }
        var candidate = host
        while true {
            if domains.contains(candidate) { return true }
            guard let dot = candidate.firstIndex(of: ".") else { return false }
            candidate = String(candidate[candidate.index(after: dot)...])
        }
    }

    static func saveDomains(_ domains: Set<String>) throws {
        guard let folder = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: appGroup) else {
            throw NSError(domain: "AdGuardDNS", code: 1,
                          userInfo: [NSLocalizedDescriptionKey: "App Group 不可用；需要先配置签名能力。"])
        }
        let data = try JSONEncoder().encode(domains.sorted())
        try data.write(to: folder.appendingPathComponent("dns-domains.json"), options: .atomic)
    }
}

/// A real DNS-over-HTTPS JSON client for explicit lookups from the app.
/// It is not a system DNS proxy: iOS app traffic is not redirected through it.
enum DNSOverHTTPSClient {
    static let endpoint = URL(string: "https://cloudflare-dns.com/dns-query")!

    static func lookup(_ hostname: String, type: String = "A") async throws -> DNSLookupResult {
        guard let host = DNSFilterEngine.normalizedHost(hostname) else {
            throw NSError(domain: "AdGuardDNS", code: 2,
                          userInfo: [NSLocalizedDescriptionKey: "请输入有效的域名"])
        }
        if DNSFilterEngine.isBlocked(host) {
            return DNSLookupResult(hostname: host, verdict: .blocked, resolver: "本地域名规则")
        }

        var components = URLComponents(url: endpoint, resolvingAgainstBaseURL: false)!
        components.queryItems = [
            URLQueryItem(name: "name", value: host),
            URLQueryItem(name: "type", value: type)
        ]
        var request = URLRequest(url: components.url!)
        request.setValue("application/dns-json", forHTTPHeaderField: "Accept")
        request.timeoutInterval = 12

        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse, http.statusCode == 200 else {
            throw URLError(.badServerResponse)
        }
        let payload = try JSONDecoder().decode(DoHJSONResponse.self, from: data)
        let addresses = (payload.Answer ?? [])
            .filter { $0.type == 1 || $0.type == 28 }
            .map(\.data)
        return DNSLookupResult(
            hostname: host,
            verdict: addresses.isEmpty ? .noAnswer : .resolved(addresses),
            resolver: "Cloudflare DNS-over-HTTPS"
        )
    }
}
