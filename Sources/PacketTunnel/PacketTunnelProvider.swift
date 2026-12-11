import Foundation
import NetworkExtension

/// Packet Tunnel extension entry point.
/// The tunnel is deliberately fail-closed until DNS packet forwarding is implemented:
/// activating an empty tunnel would either leak DNS or break connectivity.
final class PacketTunnelProvider: NEPacketTunnelProvider {
    override func startTunnel(options: [String: NSObject]?,
                              completionHandler: @escaping (Error?) -> Void) {
        let error = NSError(
            domain: "AdGuardPacketTunnel",
            code: 1001,
            userInfo: [NSLocalizedDescriptionKey:
                "Packet Tunnel 已集成，但 DNS 数据包转发引擎尚未启用。为避免断网或虚假显示保护已开启，本版本不会启动空隧道。"]
        )
        completionHandler(error)
    }

    override func stopTunnel(with reason: NEProviderStopReason,
                             completionHandler: @escaping () -> Void) {
        completionHandler()
    }
}