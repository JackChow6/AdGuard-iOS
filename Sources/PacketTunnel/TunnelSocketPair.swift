import Foundation
import Darwin

// Datagram boundaries preserve the Darwin TUN family header and IP packet.
final class TunnelSocketPair {
    let bridgeFD: Int32
    let engineFD: Int32

    init() throws {
        var descriptors: [Int32] = [-1, -1]
        guard socketpair(AF_UNIX, SOCK_DGRAM, 0, &descriptors) == 0 else {
            throw NSError(domain: NSPOSIXErrorDomain, code: Int(errno))
        }
        for fd in descriptors {
            let flags = fcntl(fd, F_GETFL)
            if flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK) < 0 {
                let code = errno
                descriptors.forEach { _ = Darwin.close($0) }
                throw NSError(domain: NSPOSIXErrorDomain, code: Int(code))
            }
            var enabled: Int32 = 1
            if setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &enabled,
                          socklen_t(MemoryLayout<Int32>.size)) != 0 {
                let code = errno
                descriptors.forEach { _ = Darwin.close($0) }
                throw NSError(domain: NSPOSIXErrorDomain, code: Int(code))
            }
        }
        bridgeFD = descriptors[0]
        engineFD = descriptors[1]
    }

    // Owner must retain this object until the engine and bridge have stopped.
    deinit {
        Darwin.close(bridgeFD)
        Darwin.close(engineFD)
    }
}
