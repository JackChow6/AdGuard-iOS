import Foundation
import Network

// One association per TCP control session. Owner must stop it when control closes.
// Maintains bounded persistent UDP flows per remote endpoint.
final class SOCKS5UDPAssociation {
    private let queue: DispatchQueue
    private let policy: OriginalPortPolicy
    private var listener: NWListener?
    private var peer: NWConnection?
    private final class Flow {
        let connection: NWConnection
        var lastActivity = DispatchTime.now()
        var pending = 0
        var receiving = false
        init(_ connection: NWConnection) { self.connection = connection }
    }
    private var flows: [Data: Flow] = [:]
    private var generation = 0

    init(policy: OriginalPortPolicy, queue: DispatchQueue) {
        self.policy = policy
        self.queue = queue
    }

    func start(completion: @escaping (Result<UInt16, Error>) -> Void) {
        guard listener == nil else {
            completion(.failure(NSError(domain: "SOCKS5UDPAssociation", code: 1)))
            return
        }
        do {
            let parameters = NWParameters.udp
            parameters.requiredLocalEndpoint = .hostPort(host: "127.0.0.1", port: .any)
            let server = try NWListener(using: parameters)
            listener = server
            var reported = false
            server.stateUpdateHandler = { [weak self, weak server] state in
                guard let self, let server, self.listener === server else { return }
                switch state {
                case .ready:
                    if !reported, let port = server.port {
                        reported = true
                        completion(.success(port.rawValue))
                    }
                case .failed(let error):
                    if !reported { reported = true; completion(.failure(error)) }
                    self.stop()
                default: break
                }
            }
            server.newConnectionHandler = { [weak self, weak server] connection in
                guard let self, let server, self.listener === server, self.peer == nil,
                      case let .hostPort(host, _) = connection.endpoint,
                      host == NWEndpoint.Host("127.0.0.1") else {
                    connection.cancel()
                    return
                }
                self.peer = connection
                connection.start(queue: self.queue)
                self.receive(connection)
            }
            server.start(queue: queue)
            scheduleSweep(generation)
        } catch { completion(.failure(error)) }
    }

    private func receive(_ connection: NWConnection) {
        guard peer === connection else { return }
        connection.receiveMessage { [weak self] data, _, _, error in
            guard let self, self.peer === connection else { return }
            guard error == nil else { self.stop(); return }
            if let data, let datagram = SOCKS5UDPDatagram.decode(data) {
                self.forward(datagram)
            }
            self.receive(connection)
        }
    }

    private func forward(_ datagram: SOCKS5UDPDatagram.Datagram) {
        guard !policy.deniesUDP(datagram),
              let key = SOCKS5UDPDatagram.encode(.init(address: datagram.address, port: datagram.port, payload: Data())),
              let port = NWEndpoint.Port(rawValue: datagram.port) else { return }
        let flow: Flow
        if let existing = flows[key] {
            flow = existing
        } else {
            guard flows.count < 32 else { return }
            let host: NWEndpoint.Host
            switch datagram.address {
            case .domain(let name): host = .name(name, nil)
            case .ipv4(let bytes):
                guard let ip = IPv4Address(bytes) else { return }
                host = .ipv4(ip)
            case .ipv6(let bytes):
                guard let ip = IPv6Address(bytes) else { return }
                host = .ipv6(ip)
            }
            let connection = NWConnection(host: host, port: port, using: .udp)
            flow = Flow(connection)
            flows[key] = flow
            connection.stateUpdateHandler = { [weak self, weak flow] state in
                guard let self, let flow, self.flows[key] === flow else { return }
                switch state {
                case .ready:
                    // Network.framework may report ready again after a path change.
                    // Keep exactly one receive loop per flow.
                    if !flow.receiving {
                        flow.receiving = true
                        self.receiveRemote(key, flow)
                    }
                case .waiting(let error):
                    NSLog("SOCKS5 upstream UDP waiting: %@", String(describing: error))
                case .failed(let error):
                    NSLog("SOCKS5 upstream UDP failed: %@", String(describing: error))
                    self.removeFlow(key, flow)
                case .cancelled: self.removeFlow(key, flow)
                default: break
                }
            }
            connection.start(queue: queue)
            queue.asyncAfter(deadline: .now() + 10) { [weak self, weak flow] in
                guard let self, let flow, self.flows[key] === flow, !flow.receiving else { return }
                NSLog("SOCKS5 upstream UDP setup timed out")
                self.removeFlow(key, flow)
            }
        }
        guard flow.pending < 32 else { return }
        flow.pending += 1
        flow.lastActivity = .now()
        flow.connection.send(content: datagram.payload, completion: .contentProcessed { [weak self, weak flow] error in
            guard let self, let flow, self.flows[key] === flow else { return }
            flow.pending -= 1
            if let error {
                NSLog("SOCKS5 upstream UDP send failed: %@", String(describing: error))
                self.removeFlow(key, flow)
            }
        })
    }

    private func receiveRemote(_ key: Data, _ flow: Flow) {
        flow.connection.receiveMessage { [weak self, weak flow] data, _, _, error in
            guard let self, let flow, self.flows[key] === flow else { return }
            if let error {
                NSLog("SOCKS5 upstream UDP receive failed: %@", String(describing: error))
                self.removeFlow(key, flow)
                return
            }
            if let data {
                flow.lastActivity = .now()
                if case let .hostPort(host, port)? = flow.connection.currentPath?.remoteEndpoint {
                    let address: SOCKS5Request.Address?
                    switch host {
                    case .ipv4(let ip): address = .ipv4(ip.rawValue)
                    case .ipv6(let ip): address = .ipv6(ip.rawValue)
                    default: address = nil
                    }
                    if let address, let response = SOCKS5UDPDatagram.encode(.init(address: address, port: port.rawValue, payload: data)) {
                        self.peer?.send(content: response, completion: .contentProcessed { _ in })
                    }
                }
            }
            self.receiveRemote(key, flow)
        }
    }

    private func removeFlow(_ key: Data, _ flow: Flow) {
        guard flows[key] === flow else { return }
        flows.removeValue(forKey: key)
        flow.connection.stateUpdateHandler = nil
        flow.connection.cancel()
    }

    private func scheduleSweep(_ token: Int) {
        queue.asyncAfter(deadline: .now() + 10) { [weak self] in
            guard let self, self.generation == token, self.listener != nil else { return }
            let now = DispatchTime.now().uptimeNanoseconds
            for (key, flow) in Array(self.flows) {
                if now - flow.lastActivity.uptimeNanoseconds >= 60_000_000_000 {
                    self.removeFlow(key, flow)
                }
            }
            self.scheduleSweep(token)
        }
    }

    func stop() {
        generation += 1
        for (key, flow) in Array(flows) { removeFlow(key, flow) }
        listener?.cancel()
        listener = nil
        peer?.cancel()
        peer = nil
    }
}
