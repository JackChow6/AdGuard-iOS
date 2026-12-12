import Foundation

// RFC 1928 UDP framing; fragmented SOCKS datagrams are deliberately unsupported.
enum SOCKS5UDPDatagram {
    struct Datagram {
        let address: SOCKS5Request.Address
        let port: UInt16
        let payload: Data
    }

    static func decode(_ input: Data) -> Datagram? {
        guard input.count >= 7, input.count <= 65507 else { return nil }
        let bytes = Array(input)
        guard bytes[0] == 0, bytes[1] == 0, bytes[2] == 0 else { return nil }
        // Reuse the CONNECT address parser: both headers have identical address layouts.
        var request = Data([5, 1, 0])
        request.append(contentsOf: bytes.dropFirst(3))
        guard case let .request(_, address, port, consumed) = SOCKS5Request.parse(request),
              consumed <= input.count else { return nil }
        return Datagram(address: address, port: port, payload: Data(bytes.dropFirst(consumed)))
    }

    static func encode(_ datagram: Datagram) -> Data? {
        guard datagram.port != 0 else { return nil }
        var result = Data([0, 0, 0])
        switch datagram.address {
        case .ipv4(let address):
            guard address.count == 4 else { return nil }
            result.append(1)
            result.append(address)
        case .ipv6(let address):
            guard address.count == 16 else { return nil }
            result.append(4)
            result.append(address)
        case .domain(let host):
            let bytes = Array(host.utf8)
            guard !bytes.isEmpty, bytes.count <= 255,
                  bytes.allSatisfy({ (65...90).contains($0) || (97...122).contains($0) || (48...57).contains($0) || $0 == 45 || $0 == 46 }) else { return nil }
            result.append(3)
            result.append(UInt8(bytes.count))
            result.append(contentsOf: bytes)
        }
        result.append(UInt8(datagram.port >> 8))
        result.append(UInt8(datagram.port & 255))
        guard datagram.payload.count <= 65507 - result.count else { return nil }
        result.append(datagram.payload)
        return result
    }
}
