import Foundation
import NetworkExtension
import Darwin

// Exclusive owner of packetFlow reads while running. Do not run alongside DNS reader.
final class TunnelPacketBridge {
    private let flow: NEPacketTunnelFlow
    private let pair: TunnelSocketPair
    private let queue = DispatchQueue(label: "adguard.tunnel.packetbridge")
    private var reader: DispatchSourceRead?
    private var running = false
    private var started = false

    init(flow: NEPacketTunnelFlow, pair: TunnelSocketPair) {
        self.flow = flow
        self.pair = pair
    }

    func start() {
        queue.async {
            guard !self.started else { return }
            self.started = true
            self.running = true
            let source = DispatchSource.makeReadSource(fileDescriptor: self.pair.bridgeFD, queue: self.queue)
            source.setEventHandler { [weak self] in self?.drain() }
            source.setCancelHandler { [pair = self.pair] in _ = pair }
            self.reader = source
            source.resume()
            self.readFlow()
        }
    }

    func stop(completion: @escaping () -> Void) {
        queue.async {
            self.running = false
            self.reader?.cancel()
            self.reader = nil
            completion()
        }
    }

    private func readFlow() {
        guard running else { return }
        flow.readPackets { [weak self] packets, protocols in
            guard let self else { return }
            self.queue.async {
                guard self.running else { return }
                for (packet, proto) in zip(packets, protocols) {
                    guard let frame = TunnelPacketFrame.encode(packet: packet, family: proto.int32Value) else { continue }
                    // Under backpressure drop the datagram rather than grow memory unboundedly.
                    _ = frame.withUnsafeBytes { bytes in
                        Darwin.send(self.pair.bridgeFD, bytes.baseAddress, bytes.count, 0)
                    }
                }
                self.readFlow()
            }
        }
    }

    private func drain() {
        guard running else { return }
        var buffer = [UInt8](repeating: 0, count: 65540)
        var packets = [Data]()
        var protocols = [NSNumber]()
        for _ in 0..<32 {
            let count = buffer.withUnsafeMutableBytes { bytes in
                Darwin.recv(pair.bridgeFD, bytes.baseAddress, bytes.count, 0)
            }
            if count < 0 {
                if errno == EINTR { continue }
                break
            }
            guard count > 0 else { break }
            guard let frame = TunnelPacketFrame.decode(Data(buffer.prefix(count))) else { continue }
            packets.append(frame.packet)
            protocols.append(NSNumber(value: frame.family))
        }
        if !packets.isEmpty {
            _ = flow.writePackets(packets, withProtocols: protocols)
        }
    }
}
