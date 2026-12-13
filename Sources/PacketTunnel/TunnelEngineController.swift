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
    private var startupPending = false
    private var startupCompletion: ((Result<Void, Error>) -> Void)?
    private var stopCompletions: [() -> Void] = []
    private var releasing = false
    private var unexpectedExitHandler: ((Error) -> Void)?

    init(ruleText: String) {
        listener = SOCKS5LocalListener(policy: OriginalPortPolicy(ruleText: ruleText))
    }

    func prepare(flow: NEPacketTunnelFlow,
                 completion: @escaping (Result<(TunnelSocketPair, String), Error>) -> Void) {
        queue.async {
            guard !self.busy, !self.releasing, self.pair == nil else {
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
            guard !self.busy, !self.releasing, let pair = self.pair, let bridge = self.bridge,
                  let config = self.preparedConfig, self.engine == nil else {
                completion(.failure(NSError(domain: "TunnelEngineController", code: 4)))
                return
            }
            self.busy = true
            self.startupPending = true
            self.startupCompletion = completion
            self.unexpectedExitHandler = onUnexpectedExit
            let engine = NativeTunnelEngine()
            self.engine = engine
            do {
                try engine.start(configuration: config, tunFileDescriptor: pair.engineFD) { result in
                    self.queue.async {
                        guard self.engine === engine else { return }
                        self.engineStarted = false
                        self.engine = nil
                        if self.startupPending {
                            self.startupPending = false
                            self.busy = false
                            let callback = self.startupCompletion
                            self.startupCompletion = nil
                            self.unexpectedExitHandler = nil
                            self.releaseAfterExit()
                            callback?(.failure(NSError(
                                domain: "TunnelEngineController",
                                code: Int(result),
                                userInfo: [NSLocalizedDescriptionKey: "HEV exited before passing the startup liveness check."]
                            )))
                        } else if !self.stopCompletions.isEmpty {
                            self.unexpectedExitHandler = nil
                            self.releaseAfterExit()
                        } else {
                            let handler = self.unexpectedExitHandler
                            self.unexpectedExitHandler = nil
                            self.releaseAfterExit()
                            handler?(NSError(domain: "TunnelEngineController", code: Int(result),
                                userInfo: [NSLocalizedDescriptionKey: "HEV native engine exited unexpectedly."]))
                        }
                    }
                }
                // HEV's C entry point blocks until shutdown and exposes no
                // explicit ready callback. Require it to remain alive for a
                // short grace period before reporting startup success.
                self.queue.asyncAfter(deadline: .now() + .milliseconds(750)) {
                    guard self.startupPending, self.engine === engine else { return }
                    guard self.stopCompletions.isEmpty else { return }
                    guard engine.isRunning else {
                        self.startupPending = false
                        self.startupCompletion = nil
                        self.engine = nil
                        self.unexpectedExitHandler = nil
                        self.releaseAfterExit()
                        completion(.failure(NSError(
                            domain: "TunnelEngineController",
                            code: 5,
                            userInfo: [NSLocalizedDescriptionKey: "HEV did not remain alive during startup validation."]
                        )))
                        return
                    }
                    self.startupPending = false
                    self.engineStarted = true
                    self.busy = false
                    self.bridge?.start()
                    let callback = self.startupCompletion
                    self.startupCompletion = nil
                    callback?(.success(()))
                }
            } catch {
                self.startupPending = false
                self.startupCompletion = nil
                self.engine = nil
                self.unexpectedExitHandler = nil
                self.releaseAfterExit()
                completion(.failure(error))
            }
        }
    }

    private var preparedConfig: String?


    func portPolicyStats(completion: @escaping (OriginalPortPolicy.Stats) -> Void) {
        queue.async {
            completion(self.listener.policyStats())
        }
    }

    func bridgeStats(completion: @escaping (TunnelPacketBridge.Stats?) -> Void) {
        queue.async {
            guard let bridge = self.bridge, self.engineStarted else { completion(nil); return }
            bridge.stats(completion: completion)
        }
    }

    func trafficStats(completion: @escaping (NativeTunnelEngine.TrafficStats?) -> Void) {
        queue.async {
            guard self.engineStarted, let engine = self.engine else {
                completion(nil)
                return
            }
            completion(engine.trafficStats())
        }
    }

    func forwardPackets(_ packets: [Data], protocols: [NSNumber]) {
        queue.async {
            guard self.engineStarted, self.stopCompletions.isEmpty, !self.releasing else { return }
            self.bridge?.forward(packets, protocols: protocols)
        }
    }

    func stopEngine(completion: @escaping () -> Void) {
        queue.async {
            self.stopCompletions.append(completion)
            if self.releasing { return }
            if let engine = self.engine {
                if self.stopCompletions.count == 1 { engine.stop() }
            } else {
                self.releaseAfterExit()
            }
        }
    }

    private func releaseAfterExit() {
        guard !releasing else { return }
        releasing = true
        releasePreparedResources {
            self.releasing = false
            let callbacks = self.stopCompletions
            self.stopCompletions.removeAll()
            callbacks.forEach { $0() }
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
