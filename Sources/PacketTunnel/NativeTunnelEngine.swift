#if PACKET_TUNNEL_EXTENSION
import Foundation
import Darwin

// Resolve HEV exports at runtime so the host app target never acquires unresolved
// C references. The PacketTunnel extension must still link/embed the HEV library.
final class NativeTunnelEngine {
    private typealias MainFromStringFn =
        @convention(c) (UnsafePointer<UInt8>, UInt32, Int32) -> Int32
    private typealias QuitFn = @convention(c) () -> Void

    private let mainFromString: MainFromStringFn?
    private let quitFunction: QuitFn?
    private let lock = NSLock()
    private var running = false
    private var stopping = false
    private var completion: ((Int32) -> Void)?

    init() {
        #if targetEnvironment(simulator)
        mainFromString = nil
        quitFunction = nil
        #else
        if let mainSymbol = dlsym(UnsafeMutableRawPointer(bitPattern: -2), "hev_socks5_tunnel_main_from_str"),
           let quitSymbol = dlsym(UnsafeMutableRawPointer(bitPattern: -2), "hev_socks5_tunnel_quit") {
            mainFromString = unsafeBitCast(mainSymbol, to: MainFromStringFn.self)
            quitFunction = unsafeBitCast(quitSymbol, to: QuitFn.self)
        } else {
            mainFromString = nil
            quitFunction = nil
        }
        #endif
    }

    func start(configuration: String, tunFileDescriptor: Int32,
               completion: @escaping (Int32) -> Void) throws {
        let config = Data(configuration.utf8)
        guard !config.isEmpty, config.count <= Int(UInt32.max), tunFileDescriptor >= 0 else {
            throw NSError(domain: "NativeTunnelEngine", code: 2)
        }
        guard let mainFromString, quitFunction != nil else {
            throw NSError(domain: "NativeTunnelEngine", code: 3,
                          userInfo: [NSLocalizedDescriptionKey: "HEV native library symbols are unavailable in PacketTunnel."])
        }

        lock.lock()
        guard !running else {
            lock.unlock()
            throw NSError(domain: "NativeTunnelEngine", code: 1)
        }
        running = true
        stopping = false
        self.completion = completion
        lock.unlock()

        DispatchQueue.global(qos: .userInitiated).async {
            let result = config.withUnsafeBytes { raw -> Int32 in
                guard let base = raw.bindMemory(to: UInt8.self).baseAddress else { return -1 }
                return mainFromString(base, UInt32(config.count), tunFileDescriptor)
            }
            self.lock.lock()
            self.running = false
            self.stopping = false
            let callback = self.completion
            self.completion = nil
            self.lock.unlock()
            callback?(result)
        }
    }

    func stop() {
        lock.lock()
        let shouldQuit = running && !stopping
        if shouldQuit { stopping = true }
        let quit = quitFunction
        lock.unlock()
        if shouldQuit { quit?() }
    }

    var isRunning: Bool {
        lock.lock()
        defer { lock.unlock() }
        return running
    }
}
#endif
