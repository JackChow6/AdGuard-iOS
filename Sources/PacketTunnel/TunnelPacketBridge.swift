import Foundation
import NetworkExtension
import Darwin

// Single PacketFlow reader; bounded nonblocking queue to the HEV socketpair.
final class TunnelPacketBridge {
    private let flow: NEPacketTunnelFlow
    private let pair: TunnelSocketPair
    private let queue = DispatchQueue(label: "adguard.tunnel.packetbridge")
    private var reader: DispatchSourceRead?
    private var writer: DispatchSourceWrite?
    private var writerSuspended = true
    private var running = false
    private var pendingFrames: [Data] = []
    private var pendingBytes = 0
    private let maxPendingPackets = 512
    private let maxPendingBytes = 2 * 1024 * 1024
    struct Stats { let toEnginePackets: UInt64; let toEngineBytes: UInt64; let fromEnginePackets: UInt64; let fromEngineBytes: UInt64; let droppedPackets: UInt64 }
    private var toEnginePackets: UInt64 = 0
    private var toEngineBytes: UInt64 = 0
    private var fromEnginePackets: UInt64 = 0
    private var fromEngineBytes: UInt64 = 0
    private var droppedPackets: UInt64 = 0

    init(flow: NEPacketTunnelFlow, pair: TunnelSocketPair) {
        self.flow = flow
        self.pair = pair
    }

    func start() {
        queue.async {
            guard !self.running else { return }
            self.running = true
            let source = DispatchSource.makeReadSource(fileDescriptor: self.pair.bridgeFD, queue: self.queue)
            source.setEventHandler { [weak self] in self?.drain() }
            self.reader = source
            source.resume()
            let writeSource = DispatchSource.makeWriteSource(fileDescriptor: self.pair.bridgeFD, queue: self.queue)
            writeSource.setEventHandler { [weak self] in self?.flushPending() }
            self.writer = writeSource
            writeSource.resume()
            writeSource.suspend()
            self.writerSuspended = true
        }
    }

    func stats(completion: @escaping (Stats) -> Void) {
        queue.async { completion(Stats(toEnginePackets: self.toEnginePackets, toEngineBytes: self.toEngineBytes, fromEnginePackets: self.fromEnginePackets, fromEngineBytes: self.fromEngineBytes, droppedPackets: self.droppedPackets)) }
    }

    func stop(completion: @escaping () -> Void) {
        queue.async {
            self.running = false
            self.pendingFrames.removeAll(keepingCapacity: false)
            self.pendingBytes = 0
            self.reader?.cancel()
            self.reader = nil
            if let writer = self.writer {
                if self.writerSuspended { writer.resume() }
                writer.cancel()
            }
            self.writer = nil
            self.writerSuspended = true
            completion()
        }
    }

    // Called only by PacketTunnelProvider's single readPackets loop.
    func forward(_ packets: [Data], protocols: [NSNumber]) {
        queue.async {
            guard self.running else { return }
            for (packet, proto) in zip(packets, protocols) {
                guard let frame = TunnelPacketFrame.encode(packet: packet, family: proto.int32Value) else { continue }
                if self.pendingFrames.isEmpty && self.send(frame) {
                    continue
                }
                guard self.pendingFrames.count < self.maxPendingPackets,
                      self.pendingBytes + frame.count <= self.maxPendingBytes else {
                    self.droppedPackets &+= 1
                    NSLog("Packet bridge queue full; dropping packet (%d bytes)", frame.count)
                    continue
                }
                self.pendingFrames.append(frame)
                self.pendingBytes += frame.count
                self.setWriterActive(true)
            }
        }
    }

    private func send(_ frame: Data) -> Bool {
        let sent = frame.withUnsafeBytes { bytes in
            Darwin.send(pair.bridgeFD, bytes.baseAddress, bytes.count, 0)
        }
        if sent == frame.count { toEnginePackets &+= 1; toEngineBytes &+= UInt64(frame.count - 4); return true }
        if sent < 0 && (errno == EAGAIN || errno == EWOULDBLOCK) { return false }
        if sent < 0 && errno == EINTR { return false }
        NSLog("Packet bridge send failed: %d", errno)
        return false
    }

    private func flushPending() {
        guard running else { return }
        while let frame = pendingFrames.first {
            let sent = frame.withUnsafeBytes { bytes in
                Darwin.send(pair.bridgeFD, bytes.baseAddress, bytes.count, 0)
            }
            if sent == frame.count {
                pendingFrames.removeFirst()
                pendingBytes -= frame.count
                toEnginePackets &+= 1
                toEngineBytes &+= UInt64(max(0, frame.count - 4))
                continue
            }
            if sent < 0 && errno == EINTR { continue }
            if sent < 0 && (errno == EAGAIN || errno == EWOULDBLOCK) { return }
            NSLog("Packet bridge queued send failed: %d", errno)
            droppedPackets &+= 1
            pendingFrames.removeFirst()
            pendingBytes -= frame.count
        }
        setWriterActive(false)
    }

    private func setWriterActive(_ active: Bool) {
        guard let writer else { return }
        if active && writerSuspended {
            writerSuspended = false
            writer.resume()
        } else if !active && !writerSuspended {
            writerSuspended = true
            writer.suspend()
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
            let written = flow.writePackets(packets, withProtocols: protocols)
            if written {
                fromEnginePackets &+= UInt64(packets.count)
                fromEngineBytes &+= UInt64(packets.reduce(0) { $0 + $1.count })
            } else {
                droppedPackets &+= UInt64(packets.count)
            }
        }
    }
}
