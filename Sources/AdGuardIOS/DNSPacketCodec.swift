import Foundation

/// Minimal DNS wire-format support for the future packet/flow proxy.
/// Supports standard single-question queries with an uncompressed QNAME.
enum DNSPacketCodec {
    struct Question {
        let hostname: String
        let type: UInt16
        let dnsClass: UInt16
        let questionEndOffset: Int
    }

    enum PacketError: Error {
        case truncated
        case unsupportedMessage
        case invalidName
    }

    static func parseQuestion(_ packet: Data) throws -> Question {
        guard packet.count >= 12 else { throw PacketError.truncated }
        let flags = readUInt16(packet, at: 2)
        let questionCount = readUInt16(packet, at: 4)
        guard flags & 0x8000 == 0, flags & 0x7800 == 0, questionCount == 1 else {
            throw PacketError.unsupportedMessage
        }

        var offset = 12
        var labels: [String] = []
        var totalLength = 0

        while true {
            guard offset < packet.count else { throw PacketError.truncated }
            let length = Int(packet[offset])
            offset += 1
            if length == 0 { break }
            // Compression pointers and reserved label encodings aren't accepted here.
            guard length <= 63, offset + length <= packet.count else {
                throw PacketError.invalidName
            }
            let labelData = packet[offset..<(offset + length)]
            guard let label = String(data: labelData, encoding: .ascii),
                  !label.isEmpty,
                  label.allSatisfy({ $0.isLetter || $0.isNumber || $0 == "-" }) else {
                throw PacketError.invalidName
            }
            totalLength += length + 1
            guard totalLength <= 255 else { throw PacketError.invalidName }
            labels.append(label.lowercased())
            offset += length
        }

        guard !labels.isEmpty, offset + 4 <= packet.count else { throw PacketError.truncated }
        let hostname = labels.joined(separator: ".")
        guard DNSFilterEngine.normalizedHost(hostname) != nil else { throw PacketError.invalidName }

        let type = readUInt16(packet, at: offset)
        let dnsClass = readUInt16(packet, at: offset + 2)
        return Question(hostname: hostname, type: type, dnsClass: dnsClass,
                        questionEndOffset: offset + 4)
    }

    /// Creates a valid NOERROR response with an empty answer section.
    /// This is suitable for a deliberately blocked DNS question (NODATA).
    static func blockedResponse(for query: Data, question: Question) -> Data {
        var response = Data(query.prefix(question.questionEndOffset))
        response[2] = (query[2] & 0x01) | 0x80 // QR + preserve RD
        response[3] = (query[3] & 0xF0) | 0x80 // RA; NOERROR
        writeUInt16(1, to: &response, at: 4)   // QDCOUNT
        writeUInt16(0, to: &response, at: 6)   // ANCOUNT
        writeUInt16(0, to: &response, at: 8)   // NSCOUNT
        writeUInt16(0, to: &response, at: 10)  // ARCOUNT
        return response
    }

    private static func readUInt16(_ data: Data, at offset: Int) -> UInt16 {
        (UInt16(data[offset]) << 8) | UInt16(data[offset + 1])
    }

    private static func writeUInt16(_ value: UInt16, to data: inout Data, at offset: Int) {
        data[offset] = UInt8((value >> 8) & 0xff)
        data[offset + 1] = UInt8(value & 0xff)
    }
}
