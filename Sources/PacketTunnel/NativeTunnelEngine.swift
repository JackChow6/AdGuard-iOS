#if PACKET_TUNNEL_EXTENSION
import Foundation

// HEV 2.21.0 C API: main_from_str blocks until quit is called.
final class NativeTunnelEngine {
    private typealias MainFromStringFn =
        @convention(c) (UnsafePointer<UInt8>, UInt32, Int32) -> Int32
    private typealias QuitFn = @convention(c) () -> Void

    private let runNative: MainFromStringFn = { bytes, length, fd in
        #if targetEnvironment(simulator)
        return -1
        #else
        return hevMainFromString(bytes, length, fd)
        #endif
    }
    private let quitNative: QuitFn = {
        #if !targetEnvironment(simulator)
        hevQuit()
        #endif
    }

    private let lock = NSLock()
    private var running = false
    private var stopping = false
    private var completion: ((Int32) -> Void)?

    func start(configuration: String, tunFileDescriptor: Int32,
               completion: @escaping (Int32) -> Void) throws {
        let config = Data(configuration.utf8)
        guard !config.isEmpty, config.count <= Int(UInt32.max), tunFileDescriptor >= 0 else {
            throw NSError(domain: "NativeTunnelEngine", code: 2)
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
                return self.runNative(base, UInt32(config.count), tunFileDescriptor)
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
        lock.unlock()
        if shouldQuit { quitNative() }
    }

    var isRunning: Bool {
        lock.lock()
        defer { lock.unlock() }
        return running
    }
}

#if !targetEnvironment(simulator)
@_silgen_name("hev_socks5_tunnel_main_from_str")
private func hevMainFromString(_ config: UnsafePointer<UInt8>,
                               _ length: UInt32, _ tunFD: Int32) -> Int32
@_silgen_name("hev_socks5_tunnel_quit")
private func hevQuit()
#endif

#endif
