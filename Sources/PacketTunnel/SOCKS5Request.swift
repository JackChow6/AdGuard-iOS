import Foundation

// Pure protocol parser. Not a running proxy or a traffic forwarding engine.
enum SOCKS5Request {
    enum Command: UInt8 {
        case connect = 1
        case udpAssociate = 3
    }

    enum Address: Equatable {
        case ipv4(Data)
        case domain(String)
        case ipv6(Data)
    }

    enum ParseResult {
        case incomplete
        case invalid
        case unsupported
        case request(Command, Address, UInt16, consumed: Int)
    }

    static func parse(_ input: Data) -> ParseResult {
        let bytes = Array(input.prefix(262))
        guard bytes.count >= 4 else { return .incomplete }
        guard bytes[0] == 5, bytes[2] == 0 else { return .invalid }
        guard let command = Command(rawValue: bytes[1]) else { return .unsupported }
        var offset = 4
        let address: Address
        switch bytes[3] {
        case 1:
            guard bytes.count >= offset + 4 else { return .incomplete }
            address = .ipv4(Data(bytes[offset..<offset + 4]))
            offset += 4
        case 4:
            guard bytes.count >= offset + 16 else { return .incomplete }
            address = .ipv6(Data(bytes[offset..<offset + 16]))
            offset += 16
        case 3:
            guard bytes.count > offset else { return .incomplete }
            let length = Int(bytes[offset])
            offset += 1
            guard length > 0 else { return .invalid }
            guard bytes.count >= offset + length else { return .incomplete }
            guard let host = String(bytes: bytes[offset..<offset + length], encoding: .ascii),
                  host.utf8.allSatisfy({ (65...90).contains($0) || (97...122).contains($0) || (48...57).contains($0) || $0 == 45 || $0 == 46 }) else { return .invalid }
            address = .domain(host.lowercased())
            offset += length
        default:
            return .unsupported
        }
        guard bytes.count >= offset + 2 else { return .incomplete }
        let port = UInt16(bytes[offset]) << 8 | UInt16(bytes[offset + 1])
        guard command != .connect || port != 0 else { return .invalid }
        return .request(command, address, port, consumed: offset + 2)
    }
}
