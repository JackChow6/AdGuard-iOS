import Darwin
import Foundation

func check(_ condition: @autoclosure () -> Bool, _ message: String) {
    guard condition() else { fatalError(message) }
}
let rules = try String(contentsOfFile: CommandLine.arguments[1], encoding: .utf8)
let policy = OriginalPortPolicy(ruleText: rules)
check(policy.blockedPorts.count == 170, "Original numeric rule count changed")
let address = SOCKS5Request.Address.ipv4(Data([127, 0, 0, 1]))
for value in 1...65535 {
    let port = UInt16(value)
    let expected = policy.blockedPorts.contains(port)
    let request = Data([5, 1, 0, 1, 127, 0, 0, 1, UInt8(port >> 8), UInt8(port & 255)])
    let parsed = SOCKS5Request.parse(request)
    check(policy.deniesTCP(parsed) == expected, "TCP mismatch at port \(port)")
    let datagram = SOCKS5UDPDatagram.Datagram(address: address, port: port, payload: Data([42]))
    guard let wire = SOCKS5UDPDatagram.encode(datagram), let decoded = SOCKS5UDPDatagram.decode(wire) else {
        fatalError("UDP roundtrip failed at port \(port)")
    }
    check(decoded.port == port && decoded.address == address && decoded.payload == Data([42]), "UDP decode mismatch")
    check(policy.deniesUDP(decoded) == expected, "UDP mismatch at port \(port)")
}
for port in policy.blockedPorts {
    let control = Data([5, 3, 0, 1, 127, 0, 0, 1, UInt8(port >> 8), UInt8(port & 255)])
    check(!policy.deniesTCP(SOCKS5Request.parse(control)), "UDP control endpoint must not be blocked")
}
check(SOCKS5UDPDatagram.decode(Data([0,0,1,1,127,0,0,1,0,53])) == nil, "Fragment must be rejected")
let denialStats = policy.stats()
check(denialStats.blockedTCP == 170, "TCP denial counter mismatch")
check(denialStats.blockedUDP == 170, "UDP denial counter mismatch")
print("PASS: all 65535 TCP and UDP ports; 170 original blocked ports; UDP control and framing")

// Exercise the ingress matcher independently of SOCKS5 for every port.
func transportPacket(port: UInt16, tcp: Bool, ipv6: Bool, extensionHeader: Bool = false) -> Data {
    let header = ipv6 ? 40 : 20
    let ext = extensionHeader && ipv6 ? 8 : 0
    let transport = tcp ? 20 : 8
    let proto: UInt8 = tcp ? 6 : 17
    var packet = Data(repeating: 0, count: header + ext + transport)
    packet[0] = ipv6 ? 0x60 : 0x45
    if ipv6 {
        packet[5] = UInt8(ext + transport)
        packet[6] = ext == 0 ? proto : 60
        if ext != 0 { packet[40] = proto }
    } else {
        packet[3] = UInt8(packet.count)
        packet[9] = proto
    }
    let offset = header + ext
    packet[offset + 2] = UInt8(port >> 8)
    packet[offset + 3] = UInt8(port & 255)
    if tcp { packet[offset + 12] = 0x50 }
    else { packet[offset + 5] = 8 }
    return packet
}
for value in 1...65535 {
    let port = UInt16(value)
    for ipv6 in [false, true] {
        for tcp in [false, true] {
            let packet = transportPacket(port: port, tcp: tcp, ipv6: ipv6)
            let expected: OriginalPortPolicy.PacketMatch? = policy.blockedPorts.contains(port) ? (tcp ? .tcp : .udp) : nil
            check(OriginalPortPolicy.packetMatch(packet, family: ipv6 ? AF_INET6 : AF_INET, ports: policy.blockedPorts) == expected, "IP ingress port mismatch")
        }
    }
}
let samplePort = policy.blockedPorts.sorted().first!
let extensionPacket = transportPacket(port: samplePort, tcp: false, ipv6: true, extensionHeader: true)
check(OriginalPortPolicy.packetMatch(extensionPacket, family: AF_INET6, ports: policy.blockedPorts) == .udp, "IPv6 destination options not parsed")
var fragment = transportPacket(port: samplePort, tcp: false, ipv6: false)
fragment[7] = 1
check(OriginalPortPolicy.packetMatch(fragment, family: AF_INET, ports: policy.blockedPorts) == nil, "Noninitial fragment misread as UDP")
check(OriginalPortPolicy.packetMatch(Data(extensionPacket.dropLast()), family: AF_INET6, ports: policy.blockedPorts) == nil, "Truncated IPv6 accepted")
print("PASS: all TCP/UDP destination ports on IPv4/IPv6, extension header and malformed packet cases")

let addresses = Set(rules.split(whereSeparator: \.isNewline).compactMap { raw -> String? in
    let line = raw.trimmingCharacters(in: .whitespacesAndNewlines)
    guard line.hasPrefix("*:"), line.hasSuffix("$network") else { return nil }
    let value = String(line.dropFirst(2).dropLast(8))
    let parts = value.split(separator: ".")
    guard parts.count == 4, parts.allSatisfy({ UInt8($0) != nil }) else { return nil }
    return value
})
check(addresses.count == 804, "Original IPv4 rule count changed")
for address in addresses {
    var packet = Data(repeating: 0, count: 40)
    packet[0] = 0x45
    packet[2] = 0
    packet[3] = 40
    packet.replaceSubrange(16..<20, with: address.split(separator: ".").map { UInt8($0)! })
    for proto: UInt8 in [6, 17, 1] {
        packet[9] = proto
        check(OriginalIPv4Policy.matches(packet, family: 2, addresses: addresses), "IPv4 match failed")
    }
    check(!OriginalIPv4Policy.matches(packet, family: 30, addresses: addresses), "Wrong family accepted")
    check(!OriginalIPv4Policy.matches(Data(packet.prefix(19)), family: 2, addresses: addresses), "Truncated packet accepted")
}
var allowed = Data(repeating: 0, count: 20)
allowed[0] = 0x45
allowed.replaceSubrange(16..<20, with: [UInt8(127),0,0,1])
check(!addresses.contains("127.0.0.1"), "Unexpected loopback rule")
check(!OriginalIPv4Policy.matches(allowed, family: 2, addresses: addresses), "Unlisted address blocked")
print("PASS: all 804 original IPv4 destinations, TCP/UDP/ICMP headers and negative cases")

let pair = try TunnelSocketPair()
var v4 = Data(repeating: 0, count: 20)
v4[0] = 0x45
v4[3] = 20
var v6 = Data(repeating: 0, count: 40)
v6[0] = 0x60
func transfer(_ packet: Data, _ family: Int32, _ sender: Int32, _ receiver: Int32) {
    guard let frame = TunnelPacketFrame.encode(packet: packet, family: family) else { fatalError("Frame encode failed") }
    check(Array(frame.prefix(4)) == [0, 0, 0, UInt8(family)], "Wrong Darwin family header")
    let sent = frame.withUnsafeBytes { Darwin.send(sender, $0.baseAddress, $0.count, 0) }
    check(sent == frame.count, "Socket send failed")
    var buffer = [UInt8](repeating: 0, count: 65540)
    let count = buffer.withUnsafeMutableBytes { Darwin.recv(receiver, $0.baseAddress, $0.count, 0) }
    check(count == frame.count, "Socket datagram boundary changed")
    guard let decoded = TunnelPacketFrame.decode(Data(buffer.prefix(count))) else { fatalError("Frame decode failed") }
    check(decoded.family == family && decoded.packet == packet, "Packet changed in transit")
}
for _ in 0..<100 {
    transfer(v4, AF_INET, pair.bridgeFD, pair.engineFD)
    transfer(v6, AF_INET6, pair.engineFD, pair.bridgeFD)
}
check(TunnelPacketFrame.encode(packet: v4, family: AF_INET6) == nil, "Wrong IP version accepted")
check(TunnelPacketFrame.decode(Data([0,0,0,2,0x45])) == nil, "Truncated frame accepted")
print("PASS: 200 bidirectional Darwin socket frame transfers")
