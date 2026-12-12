#if PACKET_TUNNEL_EXTENSION
import Foundation
import HevSocks5Tunnel

// Uses the official HevSocks5Tunnel 2.21.0 XCFramework C API.
final class NativeTunnelEngine {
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
                return Int32(hev_socks5_tunnel_main_from_str(base, UInt32(config.count), tunFileDescriptor))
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
        if shouldQuit { hev_socks5_tunnel_quit() }
    }


    struct TrafficStats {
        let transmittedPackets: UInt64
        let transmittedBytes: UInt64
        let receivedPackets: UInt64
        let receivedBytes: UInt64
    }

    func trafficStats() -> TrafficStats {
        var txPackets: Int = 0
        var txBytes: Int = 0
        var rxPackets: Int = 0
        var rxBytes: Int = 0
        withUnsafeMutablePointer(to: &txPackets) { txp in
            withUnsafeMutablePointer(to: &txBytes) { txb in
                withUnsafeMutablePointer(to: &rxPackets) { rxp in
                    withUnsafeMutablePointer(to: &rxBytes) { rxb in
                        hev_socks5_tunnel_stats(txp, txb, rxp, rxb)
                    }
                }
            }
        }
        return TrafficStats(
            transmittedPackets: UInt64(max(0, txPackets)),
            transmittedBytes: UInt64(max(0, txBytes)),
            receivedPackets: UInt64(max(0, rxPackets)),
            receivedBytes: UInt64(max(0, rxBytes))
        )
    }

    var isRunning: Bool {
        lock.lock()
        defer { lock.unlock() }
        return running
    }
}
#endif
