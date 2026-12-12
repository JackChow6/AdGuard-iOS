import Foundation
import Network

// One association per TCP control session. Owner must stop it when control closes.
// Uses single-response exchanges until persistent UDP flows are implemented.
final class SOCKS5UDPAssociation {
    private let queue: DispatchQueue
    private let policy: OriginalPortPolicy
    private var listener: NWListener?
    private var peer: NWConnection?
    private var pending = 0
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
        } catch { completion(.failure(error)) }
    }

    private func receive(_ connection: NWConnection) {
        guard peer === connection else { return }
        connection.receiveMessage { [weak self] data, _, _, error in
            guard let self, self.peer === connection else { return }
            guard error == nil else { self.stop(); return }
            if let data, self.pending < 32,
               let datagram = SOCKS5UDPDatagram.decode(data),
               !self.policy.deniesUDP(datagram) {
                self.pending += 1
                let generation = self.generation
                SOCKS5UDPRelay.exchange(data, policy: self.policy, queue: self.queue) { [weak self] response in
                    guard let self, self.generation == generation else { return }
                    self.pending -= 1
                    guard self.peer === connection, let response else { return }
                    connection.send(content: response, completion: .contentProcessed { _ in })
                }
            }
            self.receive(connection)
        }
    }

    func stop() {
        generation += 1
        pending = 0
        listener?.cancel()
        listener = nil
        peer?.cancel()
        peer = nil
    }
}
