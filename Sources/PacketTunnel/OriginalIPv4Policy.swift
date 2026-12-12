import Foundation
import Darwin

enum OriginalIPv4Policy {
    static func matches(_ packet: Data, family: Int32, addresses: Set<String>) -> Bool {
        guard family == AF_INET, packet.count >= 20, let first = packet.first,
              first >> 4 == 4, Int(first & 15) * 4 >= 20,
              packet.count >= Int(first & 15) * 4 else { return false }
        let destination = packet.dropFirst(16).prefix(4).map { String($0) }.joined(separator: ".")
        return addresses.contains(destination)
    }
}
