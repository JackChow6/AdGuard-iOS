import Foundation

// Experimental interpretation of numeric *:port$network rules.
// Apply to actual remote destinations, not the UDP ASSOCIATE control endpoint.
struct OriginalPortPolicy {
    let blockedPorts: Set<UInt16>

    init(ruleText: String) {
        var ports = Set<UInt16>()
        for raw in ruleText.split(whereSeparator: \.isNewline) {
            let line = raw.trimmingCharacters(in: .whitespacesAndNewlines)
            guard line.hasPrefix("*:"), line.hasSuffix("$network") else { continue }
            let value = line.dropFirst(2).dropLast("$network".count)
            guard !value.isEmpty, value.utf8.allSatisfy({ (48...57).contains($0) }),
                  let port = UInt16(value), port != 0 else { continue }
            ports.insert(port)
        }
        blockedPorts = ports
    }

    func deniesTCP(_ request: SOCKS5Request.ParseResult) -> Bool {
        guard case let .request(command, _, port, _) = request, command == .connect else { return false }
        return blockedPorts.contains(port)
    }

    func deniesUDP(_ datagram: SOCKS5UDPDatagram.Datagram) -> Bool {
        blockedPorts.contains(datagram.port)
    }
}
