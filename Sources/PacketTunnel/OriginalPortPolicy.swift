import Foundation
import Darwin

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

    enum PacketMatch: Equatable {
        case tcp, udp
    }

    // Match outbound destination ports before the native forwarding engine.
    // Non-initial fragments and unsupported extension headers are left to
    // the existing transport/SOCKS policy; never guess a port from payload.
    static func packetMatch(_ packet: Data, family: Int32,
                            ports: Set<UInt16>) -> PacketMatch? {
        let bytes = [UInt8](packet)
        guard !bytes.isEmpty else { return nil }
        func word(_ offset: Int) -> Int {
            Int(bytes[offset]) << 8 | Int(bytes[offset + 1])
        }
        var offset: Int
        var end: Int
        var proto: UInt8
        var fragmented = false
        if family == AF_INET {
            guard bytes.count >= 20, bytes[0] >> 4 == 4 else { return nil }
            offset = Int(bytes[0] & 15) * 4
            end = word(2)
            guard offset >= 20, end >= offset, end <= bytes.count,
                  word(6) & 0x1fff == 0 else { return nil }
            fragmented = word(6) & 0x2000 != 0
            proto = bytes[9]
        } else if family == AF_INET6 {
            guard bytes.count >= 40, bytes[0] >> 4 == 6 else { return nil }
            offset = 40
            end = 40 + word(4)
            guard end <= bytes.count else { return nil }
            proto = bytes[6]
            var extensions = 0
            while [UInt8(0), 43, 44, 51, 60].contains(proto) {
                guard extensions < 8, offset + 2 <= end else { return nil }
                extensions += 1
                let next = bytes[offset]
                let length: Int
                switch proto {
                case 44:
                    guard offset + 8 <= end, word(offset + 2) & 0xfff8 == 0 else { return nil }
                    fragmented = word(offset + 2) & 1 != 0
                    length = 8
                case 51: length = (Int(bytes[offset + 1]) + 2) * 4
                default: length = (Int(bytes[offset + 1]) + 1) * 8
                }
                guard offset + length <= end else { return nil }
                offset += length
                proto = next
            }
        } else { return nil }

        switch proto {
        case 6:
            guard offset + 20 <= end else { return nil }
            let header = Int(bytes[offset + 12] >> 4) * 4
            guard header >= 20, offset + header <= end else { return nil }
        case 17:
            guard offset + 8 <= end, word(offset + 4) >= 8,
                  fragmented || offset + word(offset + 4) <= end else { return nil }
        default: return nil
        }
        guard ports.contains(UInt16(word(offset + 2))) else { return nil }
        return proto == 6 ? .tcp : .udp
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
