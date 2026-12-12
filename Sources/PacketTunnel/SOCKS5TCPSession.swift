import Foundation
import Network

// Session for a trusted loopback-only listener. UDP association is not yet supported.
final class SOCKS5TCPSession {
    private let client: NWConnection
    private let policy: OriginalPortPolicy
    private let queue: DispatchQueue
    private var buffer = Data()
    private var negotiated = false
    private var dispatched = false
    private var closed = false
    private var relay: SOCKS5TCPRelay?

    init(client: NWConnection, policy: OriginalPortPolicy, queue: DispatchQueue) {
        self.client = client
        self.policy = policy
        self.queue = queue
    }

    func start() {
        client.start(queue: queue)
        read()
        queue.asyncAfter(deadline: .now() + 10) {
            if !self.dispatched { self.cancel() }
        }
    }

    func cancel() {
        guard !closed else { return }
        closed = true
        relay?.cancel()
        relay = nil
        client.cancel()
    }

    private func read() {
        guard !closed, !dispatched else { return }
        client.receive(minimumIncompleteLength: 1, maximumLength: 4096) { data, _, complete, error in
            guard !self.closed else { return }
            guard error == nil, !complete, let data,
                  self.buffer.count + data.count <= 8192 else { self.cancel(); return }
            self.buffer.append(data)
            self.consume()
        }
    }

    private func consume() {
        guard !closed, !dispatched else { return }
        if !negotiated {
            let bytes = Array(buffer)
            guard bytes.count >= 2 else { read(); return }
            guard bytes[0] == 5, bytes[1] > 0 else { cancel(); return }
            let end = 2 + Int(bytes[1])
            guard bytes.count >= end else { read(); return }
            let accepted = bytes[2..<end].contains(0)
            buffer = Data(bytes.dropFirst(end))
            client.send(content: Data([5, accepted ? 0 : 255]), completion: .contentProcessed { error in
                guard !self.closed else { return }
                guard error == nil, accepted else { self.cancel(); return }
                self.negotiated = true
                self.consume()
            })
            return
        }
        let request = SOCKS5Request.parse(buffer)
        switch request {
        case .incomplete: read()
        case .invalid: cancel()
        case .unsupported: reject()
        case .request(let command, _, _, let consumed):
            guard command == .connect else { reject(); return }
            dispatched = true
            let payload = Data(buffer.dropFirst(consumed))
            buffer.removeAll()
            SOCKS5TCPConnector.connect(request: request, policy: policy, client: client,
                                       queue: queue, initialPayload: payload) { relay in
                if self.closed { relay.cancel() }
                else { self.relay = relay }
            }
        }
    }

    private func reject() {
        dispatched = true
        client.send(content: Data([5, 7, 0, 1, 0, 0, 0, 0, 0, 0]),
                    completion: .contentProcessed { _ in self.cancel() })
    }
}
