import Foundation

// Configuration only. No native engine or default route is started here.
enum TunnelEngineConfiguration {
    static func make(socksPort: UInt16) -> String? {
        guard socksPort != 0 else { return nil }
        return """
        tunnel:
          mtu: 1500
          ipv4: 198.18.0.1
          ipv6: 'fd00:adad::1'
        socks5:
          address: 127.0.0.1
          port: \(socksPort)
          udp: 'udp'
        misc:
          tcp-buffer-size: 4096
          task-stack-size: 24576
          max-session-count: 64
          connect-timeout: 10000
          log-level: warn
        """
    }
}
