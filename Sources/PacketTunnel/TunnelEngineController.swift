import Foundation
import NetworkExtension

// Preparation only: native engine activation and routing are deliberately separate.
final class TunnelEngineController {
    private let queue = DispatchQueue(label: "adguard.engine.lifecycle")
    private let listener: SOCKS5LocalListener
    private var pair: TunnelSocketPair?
    private var bridge: TunnelPacketBridge?
    private var generation = 0
    private var busy = false

    init(ruleText: String) {
        listener = SOCKS5LocalListener(policy: OriginalPortPolicy(ruleText: ruleText))
    }

    func prepare(flow: NEPacketTunnelFlow,
                 completion: @escaping (Result<(TunnelSocketPair, String), Error>) -> Void) {
        queue.async {
            guard !self.busy, self.pair == nil else {
                completion(.failure(NSError(domain: "TunnelEngineController", code: 1)))
                return
            }
            self.busy = true
            self.generation += 1
            let token = self.generation
            self.listener.start { result in
                self.queue.async {
                    guard token == self.generation else {
                        completion(.failure(NSError(domain: "TunnelEngineController", code: 2)))
                        return
                    }
                    self.busy = false
                    do {
                        let port = try result.get()
                        guard let config = TunnelEngineConfiguration.make(socksPort: port) else {
                            throw NSError(domain: "TunnelEngineController", code: 3)
                        }
                        let pair = try TunnelSocketPair()
                        self.pair = pair
                        self.bridge = TunnelPacketBridge(flow: flow, pair: pair)
                        completion(.success((pair, config)))
                    } catch {
                        self.busy = true
                        self.listener.stop {
                            self.queue.async {
                                if token == self.generation { self.busy = false }
                                completion(.failure(error))
                            }
                        }
                    }
                }
            }
        }
    }

    // Call only after the native engine has exited. The caller must retain the
    // returned socket pair for the entire native engine lifetime.
    func releasePreparedResources(completion: @escaping () -> Void) {
        queue.async {
            self.generation += 1
            let token = self.generation
            self.busy = true
            let finish = {
                self.listener.stop {
                    self.queue.async {
                        if token == self.generation {
                            self.bridge = nil
                            self.pair = nil
                            self.busy = false
                        }
                        completion()
                    }
                }
            }
            if let bridge = self.bridge {
                bridge.stop(completion: finish)
            } else {
                finish()
            }
        }
    }
}
