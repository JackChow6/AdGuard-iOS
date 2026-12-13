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
    private var pending = BoundedPacketQueue(maxPackets: 512, maxBytes: 2 * 1024 * 1024)
    struct Stats { let toEnginePackets: UInt64; let toEngineBytes: UInt64; let fromEnginePackets: UInt64; let fromEngineBytes: UInt64; let droppedPackets: UInt64; let invalidOutboundFrames: UInt64; let invalidInboundFrames: UInt64; let socketSendErrors: UInt64; let socketReceiveErrors: UInt64; let packetFlowWriteErrors: UInt64 }
    private var toEnginePackets: UInt64 = 0
    private var toEngineBytes: UInt64 = 0
    private var fromEnginePackets: UInt64 = 0
    private var fromEngineBytes: UInt64 = 0
    private var droppedPackets: UInt64 = 0
    private var invalidOutboundFrames: UInt64 = 0
    private var invalidInboundFrames: UInt64 = 0
    private var socketSendErrors: UInt64 = 0
    private var socketReceiveErrors: UInt64 = 0
    private var packetFlowWriteErrors: UInt64 = 0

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
        queue.async { completion(Stats(toEnginePackets: self.toEnginePackets, toEngineBytes: self.toEngineBytes, fromEnginePackets: self.fromEnginePackets, fromEngineBytes: self.fromEngineBytes, droppedPackets: self.droppedPackets, invalidOutboundFrames: self.invalidOutboundFrames, invalidInboundFrames: self.invalidInboundFrames, socketSendErrors: self.socketSendErrors, socketReceiveErrors: self.socketReceiveErrors, packetFlowWriteErrors: self.packetFlowWriteErrors)) }
    }

    func stop(completion: @escaping () -> Void) {
        queue.async {
            self.running = false
            self.pending.removeAll()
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
            if packets.count != protocols.count {
                self.droppedPackets &+= UInt64(max(packets.count, protocols.count) - min(packets.count, protocols.count))
            }
            for (packet, proto) in zip(packets, protocols) {
                guard let frame = TunnelPacketFrame.encode(packet: packet, family: proto.int32Value) else {
                    self.invalidOutboundFrames &+= 1
                    self.droppedPackets &+= 1
                    continue
                }
                if self.pending.isEmpty && self.send(frame) {
                    continue
                }
                guard self.pending.enqueue(frame) else {
                    self.droppedPackets &+= 1
                    NSLog("Packet bridge queue full; dropping packet (%d bytes)", frame.count)
                    continue
                }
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
        socketSendErrors &+= 1
        NSLog("Packet bridge send failed: %d", errno)
        return false
    }

    private func flushPending() {
        guard running else { return }
        while let frame = pending.frames.first {
            let sent = frame.withUnsafeBytes { bytes in
                Darwin.send(pair.bridgeFD, bytes.baseAddress, bytes.count, 0)
            }
            if sent == frame.count {
                _ = pending.dequeue()
                toEnginePackets &+= 1
                toEngineBytes &+= UInt64(max(0, frame.count - 4))
                continue
            }
            if sent < 0 && errno == EINTR { continue }
            if sent < 0 && (errno == EAGAIN || errno == EWOULDBLOCK) { return }
            socketSendErrors &+= 1
            NSLog("Packet bridge queued send failed: %d", errno)
            droppedPackets &+= 1
            _ = pending.dequeue()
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
                if errno != EAGAIN && errno != EWOULDBLOCK {
                    socketReceiveErrors &+= 1
                    NSLog("Packet bridge receive failed: %d", errno)
                }
                break
            }
            guard count > 0 else { break }
            guard let frame = TunnelPacketFrame.decode(Data(buffer.prefix(count))) else {
                invalidInboundFrames &+= 1
                droppedPackets &+= 1
                continue
            }
            packets.append(frame.packet)
            protocols.append(NSNumber(value: frame.family))
        }
        if !packets.isEmpty {
            let written = flow.writePackets(packets, withProtocols: protocols)
            if written {
                fromEnginePackets &+= UInt64(packets.count)
                fromEngineBytes &+= UInt64(packets.reduce(0) { $0 + $1.count })
            } else {
                packetFlowWriteErrors &+= UInt64(packets.count)
                droppedPackets &+= UInt64(packets.count)
            }
        }
    }
}
