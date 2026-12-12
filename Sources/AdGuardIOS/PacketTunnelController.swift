import Foundation
import Combine
import NetworkExtension

@MainActor
final class PacketTunnelController: ObservableObject {
    @Published private(set) var status = "尚未配置 VPN"
    @Published private(set) var isConnected = false
    @Published private(set) var isBusy = false

    private var manager: NETunnelProviderManager?

    func refresh() async {
        do {
            let managers = try await NETunnelProviderManager.loadAllFromPreferences()
            manager = managers.first { ($0.protocolConfiguration as? NETunnelProviderProtocol)?.providerBundleIdentifier == "com.example.adguardios.PacketTunnel" }
            guard let manager else {
                status = "尚未配置 Packet Tunnel"
                isConnected = false
                return
            }
            isConnected = manager.connection.status == .connected || manager.connection.status == .connecting
            status = statusText(manager.connection.status)
        } catch {
            status = "读取 VPN 配置失败：\(error.localizedDescription)"
        }
    }

    func configureAndStart(experimentalIPv4Blocking: Bool = false, experimentalNativeEngine: Bool = false) async {
        isBusy = true
        defer { isBusy = false }
        do {
            let target = manager ?? NETunnelProviderManager()
            let proto = NETunnelProviderProtocol()
            proto.providerBundleIdentifier = "com.example.adguardios.PacketTunnel"
            proto.serverAddress = "AdGuard Local DNS Filter"
            target.protocolConfiguration = proto
            target.localizedDescription = "AdGuard"
            target.isEnabled = true
            try await target.saveToPreferences()
            try await target.loadFromPreferences()
            manager = target
            try target.connection.startVPNTunnel(options: ["experimentalIPv4Blocking": NSNumber(value: experimentalIPv4Blocking && !experimentalNativeEngine), "experimentalNativeEngine": NSNumber(value: experimentalNativeEngine)])
            status = "正在请求启动 Packet Tunnel…"
            await refresh()
        } catch {
            status = "VPN 启动失败：\(error.localizedDescription)"
        }
    }

    func stop() async {
        manager?.connection.stopVPNTunnel()
        await refresh()
    }

    private func statusText(_ value: NEVPNStatus) -> String {
        switch value {
        case .invalid: return "VPN 配置无效"
        case .disconnected: return "VPN 已断开"
        case .connecting: return "正在连接 VPN"
        case .connected: return "VPN 已连接"
        case .reasserting: return "VPN 正在重新连接"
        case .disconnecting: return "VPN 正在断开"
        @unknown default: return "VPN 状态未知"
        }
    }
}