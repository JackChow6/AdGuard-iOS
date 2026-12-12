import Foundation

// Thin lifecycle adapter for HEV 2.21.0's public C API.
// The HEV configuration must be loaded before start; this class does not load YAML.
final class NativeTunnelEngine {
    private typealias InitFn = @convention(c) (Int32) -> Int32
    private typealias RunFn = @convention(c) () -> Int32
    private typealias StopFn = @convention(c) () -> Void
    private typealias FiniFn = @convention(c) () -> Void

    private let initialize: InitFn = { fd in
        #if targetEnvironment(simulator)
        return -1
        #else
        return hevInit(fd)
        #endif
    }
    private let runEngine: RunFn = {
        #if targetEnvironment(simulator)
        return -1
        #else
        return hevRun()
        #endif
    }
    private let stopEngine: StopFn = {
        #if !targetEnvironment(simulator)
        hevStop()
        #endif
    }
    private let finalize: FiniFn = {
        #if !targetEnvironment(simulator)
        hevFini()
        #endif
    }

    private let lock = NSLock()
    private var running = false
    private var initialized = false
    private var completion: ((Int32) -> Void)?

    func start(tunFileDescriptor: Int32, completion: @escaping (Int32) -> Void) throws {
        lock.lock()
        guard !initialized, !running else {
            lock.unlock()
            throw NSError(domain: "NativeTunnelEngine", code: 1)
        }
        let result = initialize(tunFileDescriptor)
        guard result == 0 else {
            lock.unlock()
            throw NSError(domain: "NativeTunnelEngine", code: Int(result))
        }
        initialized = true
        running = true
        self.completion = completion
        lock.unlock()

        DispatchQueue.global(qos: .userInitiated).async {
            let runResult = self.runEngine()
            self.lock.lock()
            let shouldFinalize = self.initialized
            self.initialized = false
            self.running = false
            let callback = self.completion
            self.completion = nil
            self.lock.unlock()
            if shouldFinalize { self.finalize() }
            callback?(runResult)
        }
    }

    func stop() {
        lock.lock()
        let shouldStop = initialized && running
        lock.unlock()
        if shouldStop { stopEngine() }
    }
}

// Exact C symbols exported by hev-socks5-tunnel 2.21.0.
#if !targetEnvironment(simulator)
@_silgen_name("hev_socks5_tunnel_init")
private func hevInit(_ tunFD: Int32) -> Int32
@_silgen_name("hev_socks5_tunnel_run")
private func hevRun() -> Int32
@_silgen_name("hev_socks5_tunnel_stop")
private func hevStop()
@_silgen_name("hev_socks5_tunnel_fini")
private func hevFini()
#endif
