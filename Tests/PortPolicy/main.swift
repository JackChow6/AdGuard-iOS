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
print("PASS: all 65535 TCP and UDP ports; 170 original blocked ports; UDP control and framing")
