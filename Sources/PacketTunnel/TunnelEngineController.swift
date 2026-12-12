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
    private var engine: NativeTunnelEngine?
    private var engineStarted = false
    private var engineStopCompletion: (() -> Void)?
    private var unexpectedExitHandler: ((Error) -> Void)?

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
                        self.preparedConfig = config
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


    // Starts HEV against the socketpair engine endpoint. This does not change
    // NetworkExtension routes; the provider must opt in separately after tests.
    func startPrepared(onUnexpectedExit: @escaping (Error) -> Void = { _ in },
                        completion: @escaping (Result<Void, Error>) -> Void) {
        queue.async {
            guard !self.busy, let pair = self.pair, let bridge = self.bridge,
                  let config = self.preparedConfig, self.engine == nil else {
                completion(.failure(NSError(domain: "TunnelEngineController", code: 4)))
                return
            }
            self.busy = true
            self.unexpectedExitHandler = onUnexpectedExit
            let engine = NativeTunnelEngine()
            self.engine = engine
            do {
                try engine.start(configuration: config, tunFileDescriptor: pair.engineFD) { result in
                    self.queue.async {
                        self.engineStarted = false
                        self.engine = nil
                        if let stopped = self.engineStopCompletion {
                            self.engineStopCompletion = nil
                            stopped()
                        }
                        if result != 0, self.engineStopCompletion == nil {
                            self.busy = false
                            self.unexpectedExitHandler?(NSError(
                                domain: "TunnelEngineController",
                                code: Int(result),
                                userInfo: [NSLocalizedDescriptionKey: "HEV native engine exited unexpectedly."]
                            ))
                        }
                    }
                }
                self.engineStarted = true
                bridge.start()
                self.busy = false
                completion(.success(()))
            } catch {
                self.engine = nil
                self.busy = false
                completion(.failure(error))
            }
        }
    }

    private var preparedConfig: String?

    func forwardPackets(_ packets: [Data], protocols: [NSNumber]) {
        bridge?.forward(packets, protocols: protocols)
    }

    func stopEngine(completion: @escaping () -> Void) {
        queue.async {
            guard let engine = self.engine, self.engineStarted else {
                self.releasePreparedResources(completion: completion)
                return
            }
            self.engineStopCompletion = {
                self.unexpectedExitHandler = nil
                self.releasePreparedResources(completion: completion)
            }
            engine.stop()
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
                            self.preparedConfig = nil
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
