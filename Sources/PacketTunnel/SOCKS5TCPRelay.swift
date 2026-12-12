import Foundation
import Network

// Owns two established connections on a single serial queue.
// Caller must complete SOCKS negotiation and apply destination policy first.
final class SOCKS5TCPRelay {
    private let client: NWConnection
    private let upstream: NWConnection
    private let queue: DispatchQueue
    private var closed = false
    private var completedDirections = 0
    private var started = false
    private var completion: (() -> Void)?

    init(client: NWConnection, upstream: NWConnection, queue: DispatchQueue) {
        self.client = client
        self.upstream = upstream
        self.queue = queue
    }

    func start(initialPayload: Data = Data(), completion: @escaping () -> Void) {
        queue.async {
            guard !self.closed, !self.started else { return }
            self.started = true
            self.completion = completion
            self.pump(from: self.upstream, to: self.client)
            if initialPayload.isEmpty {
                self.pump(from: self.client, to: self.upstream)
            } else {
                self.upstream.send(content: initialPayload, completion: .contentProcessed { error in
                    if error != nil { self.finish() }
                    else { self.pump(from: self.client, to: self.upstream) }
                })
            }
        }
    }

    func cancel() {
        queue.async { self.finish() }
    }

    private func pump(from source: NWConnection, to destination: NWConnection) {
        guard !closed else { return }
        source.receive(minimumIncompleteLength: 1, maximumLength: 16384) { data, _, complete, error in
            guard !self.closed else { return }
            guard error == nil else { self.finish(); return }
            if complete {
                destination.send(content: data, contentContext: .finalMessage, isComplete: true,
                                 completion: .contentProcessed { error in
                    guard !self.closed else { return }
                    if error != nil { self.finish(); return }
                    self.completedDirections += 1
                    if self.completedDirections == 2 { self.finish() }
                })
            } else if let data, !data.isEmpty {
                destination.send(content: data, completion: .contentProcessed { error in
                    if error != nil { self.finish() }
                    else { self.pump(from: source, to: destination) }
                })
            } else {
                self.pump(from: source, to: destination)
            }
        }
    }

    private func finish() {
        guard !closed else { return }
        closed = true
        client.cancel()
        upstream.cancel()
        let callback = completion
        completion = nil
        callback?()
    }
}
