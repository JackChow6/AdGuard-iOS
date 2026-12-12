import Foundation
import Network

// Experimental standalone listener. Not started by the packet tunnel yet.
final class SOCKS5LocalListener {
    private let queue = DispatchQueue(label: "adguard.socks5.listener")
    private let policy: OriginalPortPolicy
    private var listener: NWListener?
    private var sessions: [UUID: SOCKS5TCPSession] = [:]

    init(policy: OriginalPortPolicy) {
        self.policy = policy
    }

    func start(completion: @escaping (Result<UInt16, Error>) -> Void) {
        queue.async {
            guard self.listener == nil else {
                completion(.failure(NSError(domain: "SOCKS5LocalListener", code: 1)))
                return
            }
            do {
                let parameters = NWParameters.tcp
                parameters.requiredLocalEndpoint = .hostPort(host: "127.0.0.1", port: .any)
                let listener = try NWListener(using: parameters)
                self.listener = listener
                var reported = false
                listener.stateUpdateHandler = { [weak self, weak listener] state in
                    guard let self, let listener, self.listener === listener else { return }
                    switch state {
                    case .ready:
                        if !reported, let port = listener.port {
                            reported = true
                            completion(.success(port.rawValue))
                        }
                    case .failed(let error):
                        if !reported { reported = true; completion(.failure(error)) }
                        self.stopOnQueue()
                    case .cancelled:
                        if !reported {
                            reported = true
                            completion(.failure(NSError(domain: "SOCKS5LocalListener", code: 2)))
                        }
                    default: break
                    }
                }
                listener.newConnectionHandler = { [weak self] connection in
                    guard let self, self.listener != nil, self.sessions.count < 64,
                          case let .hostPort(host, _) = connection.endpoint,
                          host == NWEndpoint.Host("127.0.0.1") else {
                        connection.cancel()
                        return
                    }
                    let id = UUID()
                    let session = SOCKS5TCPSession(client: connection, policy: self.policy, queue: self.queue)
                    self.sessions[id] = session
                    connection.stateUpdateHandler = { [weak self] state in
                        switch state {
                        case .failed, .cancelled:
                            self?.sessions.removeValue(forKey: id)?.cancel()
                        default: break
                        }
                    }
                    session.start()
                }
                listener.start(queue: self.queue)
            } catch {
                completion(.failure(error))
            }
        }
    }

    func stop() {
        queue.async { self.stopOnQueue() }
    }

    private func stopOnQueue() {
        listener?.cancel()
        listener = nil
        let active = Array(sessions.values)
        sessions.removeAll()
        for session in active { session.cancel() }
    }
}
