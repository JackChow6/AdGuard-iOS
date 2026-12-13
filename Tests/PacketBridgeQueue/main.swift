import Foundation

func expect(_ value: @autoclosure () -> Bool, _ message: String) {
    if !value() { fatalError(message) }
}
var queue = BoundedPacketQueue(maxPackets: 512, maxBytes: 2 * 1024 * 1024)
let frame = Data(repeating: 0x5a, count: 4096)
for index in 0..<512 {
    expect(queue.enqueue(frame), "Should accept packet \(index)")
}
expect(queue.count == 512, "Packet cap mismatch")
expect(queue.byteCount == 512 * 4096, "Byte accounting mismatch")
expect(!queue.enqueue(Data([1])), "Must reject packet above packet cap")
for _ in 0..<256 {
    expect(queue.dequeue() == frame, "FIFO order/data mismatch")
}
expect(queue.count == 256 && queue.byteCount == 256 * 4096, "Dequeue accounting mismatch")
for _ in 0..<256 {
    expect(queue.enqueue(frame), "Should accept after dequeue")
}
expect(queue.count == 512, "Queue should refill")
queue.removeAll()
expect(queue.isEmpty && queue.byteCount == 0, "Clear should reset queue")
var byteLimited = BoundedPacketQueue(maxPackets: 100, maxBytes: 8192)
expect(byteLimited.enqueue(Data(repeating: 1, count: 4096)), "First byte-limited packet")
expect(byteLimited.enqueue(Data(repeating: 2, count: 4096)), "Second byte-limited packet")
expect(!byteLimited.enqueue(Data([3])), "Must reject above byte cap")
expect(byteLimited.dequeue()?.count == 4096, "Byte-limited FIFO")
expect(byteLimited.enqueue(Data([4])), "Should accept after byte capacity released")
print("PASS: bounded queue packet cap, byte cap, FIFO, accounting, refill and clear")
