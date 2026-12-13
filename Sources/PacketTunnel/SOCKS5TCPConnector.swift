import Foundation
import Network

// Called by a future local SOCKS5 session after negotiation.
// Both connections must use the supplied serial queue.
enum SOCKS5TCPConnector {
    static func connect(request: SOCKS5Request.ParseResult,
                        policy: OriginalPortPolicy,
                        client: NWConnection,
                        queue: DispatchQueue,
                        initialPayload: Data = Data(),
                        onRelay: @escaping (SOCKS5TCPRelay) -> Void) {
        guard case let .request(command, address, port, _) = request,
              command == .connect else {
            reject(client, code: 7)
            return
        }
        guard !policy.deniesTCP(request) else {
            reject(client, code: 2)
            return
        }
        let host: NWEndpoint.Host
        switch address {
        case .domain(let name): host = .name(name, nil)
        case .ipv4(let bytes):
            guard let ip = IPv4Address(bytes) else { reject(client, code: 8); return }
            host = .ipv4(ip)
        case .ipv6(let bytes):
            guard let ip = IPv6Address(bytes) else { reject(client, code: 8); return }
            host = .ipv6(ip)
        }
        guard let endpointPort = NWEndpoint.Port(rawValue: port) else {
            reject(client, code: 1)
            return
        }
        let upstream = NWConnection(host: host, port: endpointPort, using: .tcp)
        var pending = true
        upstream.stateUpdateHandler = { state in
            guard pending else { return }
            switch state {
            case .ready:
                pending = false
                upstream.stateUpdateHandler = nil
                client.send(content: reply(0), completion: .contentProcessed { error in
                    guard error == nil else { upstream.cancel(); client.cancel(); return }
                    let relay = SOCKS5TCPRelay(client: client, upstream: upstream, queue: queue)
                    onRelay(relay)
                    relay.start(initialPayload: initialPayload, completion: {})
                })
            case .failed(let error):
                NSLog("SOCKS5 upstream TCP failed: %@", String(describing: error))
                pending = false
                upstream.stateUpdateHandler = nil
                upstream.cancel()
                reject(client, code: 4)
            case .cancelled:
                pending = false
                upstream.stateUpdateHandler = nil
                upstream.cancel()
                reject(client, code: 4)
            case .waiting(let error):
                NSLog("SOCKS5 upstream TCP waiting: %@", String(describing: error))
            default: break
            }
        }
        upstream.start(queue: queue)
        queue.asyncAfter(deadline: .now() + 10) {
            guard pending else { return }
            NSLog("SOCKS5 upstream TCP connection timed out")
            pending = false
            upstream.stateUpdateHandler = nil
            upstream.cancel()
            reject(client, code: 4)
        }
    }

    private static func reply(_ code: UInt8) -> Data {
        Data([5, code, 0, 1, 0, 0, 0, 0, 0, 0])
    }

    private static func reject(_ client: NWConnection, code: UInt8) {
        client.send(content: reply(code), completion: .contentProcessed { _ in client.cancel() })
    }
}
