import Foundation
import Combine
import NetworkExtension

@MainActor
final class SystemDNSSettings: ObservableObject {
    @Published private(set) var status = "尚未检查系统 DNS 状态"
    @Published private(set) var isEnabled = false
    @Published private(set) var isConfigured = false

    private let manager = NEDNSSettingsManager.shared()
    private let resolverURL = URL(string: "https://dns.adguard-dns.com/dns-query")!

    func refresh() async {
        do {
            try await loadPreferences()
            isEnabled = manager.isEnabled
            isConfigured = manager.dnsSettings != nil
            status = isEnabled ? "系统加密 DNS 已启用" :
                (isConfigured ? "配置已安装，等待在 iOS 设置中启用" : "尚未安装系统 DNS 配置")
        } catch {
            status = "读取系统 DNS 配置失败：\\(error.localizedDescription)"
        }
    }

    func installAdGuardDNS() async {
        do {
            try await loadPreferences()
            let settings = NEDNSOverHTTPSSettings(servers: ["94.140.14.14", "94.140.15.15"])
            settings.serverURL = resolverURL
            settings.matchDomains = [""]
            manager.localizedDescription = "AdGuard 加密 DNS"
            manager.dnsSettings = settings
            try await savePreferences()
            isConfigured = true
            isEnabled = manager.isEnabled
            status = isEnabled ? "系统加密 DNS 已启用" : "配置已安装，请到 iOS 设置中手动启用"
        } catch {
            status = "安装失败：\\(error.localizedDescription)"
        }
    }

    func removeConfiguration() async {
        do {
            try await loadPreferences()
            try await removePreferences()
            isConfigured = false
            isEnabled = false
            status = "系统 DNS 配置已移除"
        } catch {
            status = "移除失败：\\(error.localizedDescription)"
        }
    }

    private func loadPreferences() async throws {
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
            manager.loadFromPreferences { error in
                if let error { continuation.resume(throwing: error) }
                else { continuation.resume() }
            }
        }
    }

    private func savePreferences() async throws {
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
            manager.saveToPreferences { error in
                if let error { continuation.resume(throwing: error) }
                else { continuation.resume() }
            }
        }
    }

    private func removePreferences() async throws {
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
            manager.removeFromPreferences { error in
                if let error { continuation.resume(throwing: error) }
                else { continuation.resume() }
            }
        }
    }
}
