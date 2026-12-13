import Foundation

/// FIFO queue bounded by both packet count and total framed bytes.
/// All access must be serialized by the owning bridge queue.
struct BoundedPacketQueue {
    let maxPackets: Int
    let maxBytes: Int
    private(set) var frames: [Data] = []
    private(set) var byteCount = 0

    init(maxPackets: Int = 512, maxBytes: Int = 2 * 1024 * 1024) {
        precondition(maxPackets > 0 && maxBytes > 0)
        self.maxPackets = maxPackets
        self.maxBytes = maxBytes
    }

    var isEmpty: Bool { frames.isEmpty }
    var count: Int { frames.count }

    @discardableResult
    mutating func enqueue(_ frame: Data) -> Bool {
        guard !frame.isEmpty,
              frames.count < maxPackets,
              byteCount <= maxBytes - frame.count else { return false }
        frames.append(frame)
        byteCount += frame.count
        return true
    }

    mutating func dequeue() -> Data? {
        guard !frames.isEmpty else { return nil }
        let frame = frames.removeFirst()
        byteCount -= frame.count
        return frame
    }

    mutating func removeAll() {
        frames.removeAll(keepingCapacity: false)
        byteCount = 0
    }
}
