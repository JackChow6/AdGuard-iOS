import Foundation
import Darwin

// HEV 2.21.0 uses HEV_TUNNEL_GENERIC_HEAD on Darwin:
// a four-byte network-order address family followed by one IP packet.
enum TunnelPacketFrame {
    static func encode(packet: Data, family: Int32) -> Data? {
        guard valid(packet, family: family) else { return nil }
        var header = UInt32(family).bigEndian
        var frame = withUnsafeBytes(of: &header) { Data($0) }
        frame.append(packet)
        return frame
    }

    static func decode(_ frame: Data) -> (packet: Data, family: Int32)? {
        guard frame.count >= 5, frame.count <= 65539 else { return nil }
        let family = frame.prefix(4).reduce(UInt32(0)) { ($0 << 8) | UInt32($1) }
        guard family == UInt32(AF_INET) || family == UInt32(AF_INET6) else { return nil }
        let packet = Data(frame.dropFirst(4))
        guard valid(packet, family: Int32(family)) else { return nil }
        return (packet, Int32(family))
    }

    private static func valid(_ packet: Data, family: Int32) -> Bool {
        guard let first = packet.first, packet.count <= 65535 else { return false }
        switch family {
        case AF_INET:
            let headerLength = Int(first & 15) * 4
            return first >> 4 == 4 && headerLength >= 20 && packet.count >= headerLength
        case AF_INET6:
            return first >> 4 == 6 && packet.count >= 40
        default:
            return false
        }
    }
}
