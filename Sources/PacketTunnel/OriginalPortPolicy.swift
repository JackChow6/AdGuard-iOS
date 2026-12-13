import Foundation

// Experimental interpretation of numeric *:port$network rules.
// Counters record only actual policy denials in the SOCKS5 TCP/UDP path.
final class OriginalPortPolicy {
    struct Stats {
        let blockedTCP: UInt64
        let blockedUDP: UInt64
    }

    let blockedPorts: Set<UInt16>
    private let lock = NSLock()
    private var blockedTCPCount: UInt64 = 0
    private var blockedUDPCount: UInt64 = 0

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
        guard case let .request(command, _, port, _) = request, command == .connect,
              blockedPorts.contains(port) else { return false }
        lock.lock()
        blockedTCPCount &+= 1
        lock.unlock()
        return true
    }

    func deniesUDP(_ datagram: SOCKS5UDPDatagram.Datagram) -> Bool {
        guard blockedPorts.contains(datagram.port) else { return false }
        lock.lock()
        blockedUDPCount &+= 1
        lock.unlock()
        return true
    }

    func stats() -> Stats {
        lock.lock()
        defer { lock.unlock() }
        return Stats(blockedTCP: blockedTCPCount, blockedUDP: blockedUDPCount)
    }
}
