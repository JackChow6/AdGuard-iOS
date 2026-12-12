import Foundation
import Network

// One bounded request/response exchange. A future association service owns
// client authentication, endpoint binding and concurrency limits.
enum SOCKS5UDPRelay {
    static func exchange(_ packet: Data, policy: OriginalPortPolicy,
                         queue: DispatchQueue, completion: @escaping (Data?) -> Void) {
        queue.async {
            guard let datagram = SOCKS5UDPDatagram.decode(packet),
                  !policy.deniesUDP(datagram),
                  let port = NWEndpoint.Port(rawValue: datagram.port) else {
                completion(nil)
                return
            }
            let host: NWEndpoint.Host
            switch datagram.address {
            case .domain(let name): host = .name(name, nil)
            case .ipv4(let bytes):
                guard let ip = IPv4Address(bytes) else { completion(nil); return }
                host = .ipv4(ip)
            case .ipv6(let bytes):
                guard let ip = IPv6Address(bytes) else { completion(nil); return }
                host = .ipv6(ip)
            }
            let connection = NWConnection(host: host, port: port, using: .udp)
            var finished = false
            var sent = false
            func finish(_ response: Data?) {
                guard !finished else { return }
                finished = true
                connection.stateUpdateHandler = nil
                connection.cancel()
                completion(response)
            }
            connection.stateUpdateHandler = { state in
                guard !finished else { return }
                switch state {
                case .ready:
                    guard !sent else { return }
                    sent = true
                    connection.send(content: datagram.payload, completion: .contentProcessed { error in
                        guard !finished else { return }
                        guard error == nil else { finish(nil); return }
                        connection.receiveMessage { data, _, _, error in
                            guard !finished else { return }
                            guard error == nil, let data else { finish(nil); return }
                            // Report the resolved remote endpoint, not an arbitrary client-supplied address.
                            guard case let .hostPort(remoteHost, remotePort)? = connection.currentPath?.remoteEndpoint else {
                                finish(nil); return
                            }
                            let address: SOCKS5Request.Address
                            switch remoteHost {
                            case .ipv4(let ip): address = .ipv4(ip.rawValue)
                            case .ipv6(let ip): address = .ipv6(ip.rawValue)
                            default: finish(nil); return
                            }
                            finish(SOCKS5UDPDatagram.encode(.init(address: address, port: remotePort.rawValue, payload: data)))
                        }
                    })
                case .failed, .cancelled: finish(nil)
                default: break
                }
            }
            connection.start(queue: queue)
            queue.asyncAfter(deadline: .now() + 10) { finish(nil) }
        }
    }
}
