import Foundation
import Combine
import NetworkExtension
import Network

@MainActor
final class PacketTunnelController: ObservableObject {
    @Published private(set) var status = "尚未配置 VPN"
    @Published private(set) var isConnected = false
    @Published private(set) var isBusy = false

    private var manager: NETunnelProviderManager?
    private var statusObserver: AnyCancellable?

    private func observeStatus() {
        statusObserver?.cancel()
        guard let connection = manager?.connection else { return }
        statusObserver = NotificationCenter.default.publisher(for: .NEVPNStatusDidChange, object: connection)
            .receive(on: DispatchQueue.main)
            .sink { [weak self] _ in
                Task { @MainActor [weak self] in self?.syncStatus() }
            }
        syncStatus()
    }

    private func syncStatus() {
        guard let connection = manager?.connection else { return }
        let state = connection.status
        isConnected = state == .connected || state == .connecting || state == .reasserting
        status = statusText(state)
        if state == .disconnected || state == .invalid {
            connection.fetchLastDisconnectError { [weak self] error in
                guard let error = error as NSError? else { return }
                let detail = "\(error.domain) / \(error.code)：\(error.localizedDescription)"
                Task { @MainActor [weak self] in
                    guard let self, self.manager?.connection === connection,
                          connection.status == state else { return }
                    self.status = self.statusText(state) + "；最近断开错误：" + detail
                }
            }
        }
    }

    // Re-signing can change both the app and extension bundle identifiers.
    // Resolve the actual embedded packet-tunnel extension instead of assuming
    // the identifier used by the unsigned Xcode project.
    private var providerIdentifier: String? {
        guard let plugins = Bundle.main.builtInPlugInsURL,
              let urls = try? FileManager.default.contentsOfDirectory(at: plugins, includingPropertiesForKeys: nil) else { return nil }
        let providers = urls.compactMap { url -> String? in
            guard url.pathExtension == "appex", let bundle = Bundle(url: url),
                  let extensionInfo = bundle.infoDictionary?["NSExtension"] as? [String: Any],
                  extensionInfo["NSExtensionPointIdentifier"] as? String == "com.apple.networkextension.packet-tunnel" else { return nil }
            return bundle.bundleIdentifier
        }
        return providers.count == 1 ? providers.first : nil
    }

    func refresh() async {
        do {
            guard let identifier = providerIdentifier else {
                manager = nil
                isConnected = false
                status = "安装包缺少可识别的 Packet Tunnel 扩展，请检查签名或重装"
                return
            }
            let managers = try await NETunnelProviderManager.loadAllFromPreferences()
            manager = managers.first { ($0.protocolConfiguration as? NETunnelProviderProtocol)?.providerBundleIdentifier == identifier }
            guard let manager else {
                status = "尚未配置 Packet Tunnel"
                isConnected = false
                return
            }
            observeStatus()
        } catch {
            status = "读取 VPN 配置失败：\(error.localizedDescription)"
        }
    }

    func configureAndStart(experimentalIPv4Blocking: Bool = false, experimentalNativeEngine: Bool = false, dnsFilteringEnabled: Bool = false) async {
        isBusy = true
        defer { isBusy = false }
        do {
            guard let identifier = providerIdentifier else {
                status = "无法识别安装包内 VPN 扩展，未启动 VPN"
                return
            }
            let managers = try await NETunnelProviderManager.loadAllFromPreferences()
            let target = managers.first { ($0.protocolConfiguration as? NETunnelProviderProtocol)?.providerBundleIdentifier == identifier } ?? NETunnelProviderManager()
            let proto = NETunnelProviderProtocol()
            proto.providerBundleIdentifier = identifier
            proto.serverAddress = "AdGuard Local DNS Filter"
            proto.providerConfiguration = ["experimentalIPv4Blocking": NSNumber(value: experimentalIPv4Blocking), "experimentalNativeEngine": NSNumber(value: experimentalNativeEngine), "dnsFilteringEnabled": NSNumber(value: dnsFilteringEnabled)]
            target.protocolConfiguration = proto
            target.localizedDescription = "AdGuard"
            target.isEnabled = true
            try await target.saveToPreferences()
            try await target.loadFromPreferences()
            manager = target
            observeStatus()
            try target.connection.startVPNTunnel(options: ["experimentalIPv4Blocking": NSNumber(value: experimentalIPv4Blocking), "experimentalNativeEngine": NSNumber(value: experimentalNativeEngine), "dnsFilteringEnabled": NSNumber(value: dnsFilteringEnabled)])
            status = "正在请求启动 Packet Tunnel…"
            syncStatus()
        } catch {
            status = "VPN 启动失败：\(error.localizedDescription)"
        }
    }


    func fetchTrafficStats() async -> String {
        guard let session = manager?.connection as? NETunnelProviderSession else {
            return "VPN 尚未连接"
        }
        guard session.status == .connected else { return "VPN 尚未完成连接：\(statusText(session.status))" }
        let config = (manager?.protocolConfiguration as? NETunnelProviderProtocol)?.providerConfiguration
        let selective = (config?["experimentalIPv4Blocking"] as? NSNumber)?.boolValue == true &&
            (config?["experimentalNativeEngine"] as? NSNumber)?.boolValue != true &&
            (config?["dnsFilteringEnabled"] as? NSNumber)?.boolValue != true
        if selective {
            // The local data-plane probe is the verified statistics path on
            // devices where provider messages return nil. Do not require IPC.
            return await Self.runLocalProbe()
        }
        let result = await fetchProviderTrafficStats(session)
        guard !result.valid, !Task.isCancelled, manager?.connection === session,
              session.status == .connected else { return result.text }
        let probe = await Self.runLocalProbe()
        return probe + "\n\n系统消息接口：未取得统计，HEV 详细计数不可用。\n" + result.text
    }

    private func fetchProviderTrafficStats(_ session: NETunnelProviderSession) async -> (text: String, valid: Bool) {
        return await withCheckedContinuation { continuation in
            let lock = NSLock()
            var completed = false
            func finish(_ message: String, valid: Bool = false) {
                lock.lock()
                guard !completed else { lock.unlock(); return }
                completed = true
                lock.unlock()
                continuation.resume(returning: (text: message, valid: valid))
            }
            DispatchQueue.global(qos: .utility).asyncAfter(deadline: .now() + 6) {
                finish("VPN 扩展通信超时（6 秒）；尚未确认拦截运行。")
            }
            let payload = (try? JSONSerialization.data(withJSONObject: ["command": "stats"])) ?? Data()
            do {
                try session.sendProviderMessage(payload) { data in
                    guard let data else {
                        // Probe the extension without touching HEV or bridge queues.
                        let ping = Data("{\"command\":\"ping\"}".utf8)
                        do {
                            try session.sendProviderMessage(ping) { response in
                                if let response,
                                   let object = try? JSONSerialization.jsonObject(with: response) as? [String: Any],
                                   object["alive"] as? Bool == true {
                                    finish("VPN 扩展仍在运行，但统计请求失败。请关闭全局转发后重试。")
                                } else {
                                    session.fetchLastDisconnectError { error in
                                        if let e = error as NSError? {
                                            finish("VPN 扩展无心跳；最近断开错误：\(e.domain) / \(e.code)：\(e.localizedDescription)")
                                        } else {
                                            finish("VPN 扩展无心跳；系统未提供断开错误。当前连接状态：\(session.status.rawValue)。不能确认拦截运行。")
                                        }
                                    }
                                }
                            }
                        } catch {
                            finish("VPN 扩展通信失败：\(error.localizedDescription)")
                        }
                        return
                    }
                    guard let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
                        finish("VPN 扩展返回的统计数据格式无效")
                        return
                    }
                    if let error = object["error"] as? String {
                        finish(error)
                        return
                    }
                    func number(_ key: String) -> String {
                        guard let value = object[key] as? NSNumber else { return "不可用" }
                        return String(value.uint64Value)
                    }
                    let text = """
                    扩展通信：正常
                    拦截模式：\(object["ipv4OnlyMode"] as? Bool == true ? "仅 IPv4（DNS 不接管）" : "DNS 或全局模式")
                    DNS 实际状态：\(object["dnsFilteringEnabled"] as? Bool == true ? "开启" : "关闭")
                    DNS 预检选定上游：\(object["dnsUpstream"] as? String ?? "未知")
                    DNS 预检异常：\(object["dnsStartupFailure"] as? String ?? "")
                    已加载 IPv4 规则：\(number("loadedIPv4Rules")) 条
                    已加载端口规则：\(number("loadedPortRules")) 条（仅全局模式执行）
                    统计状态：\(object["statisticsPartial"] as? Bool == true ? "部分数据（转发队列超时）" : "已返回")
                    HEV 桥接运行：\((object["engineRunning"] as? Bool).map { $0 ? "是" : "否" } ?? "未知")
                    HEV 原生统计：\(object["nativeStatsAvailable"] as? Bool == false ? "诊断版暂时停用" : "见下方")
                    进入引擎：\(number("packetsToEngine")) 包 / \(number("bytesToEngine")) 字节
                    离开引擎：\(number("packetsFromEngine")) 包 / \(number("bytesFromEngine")) 字节
                    桥接丢包：\(number("bridgeDroppedPackets")) 包
                    出站格式错误：\(object["invalidOutboundFrames"] == nil ? "不可用" : String(number("invalidOutboundFrames")))
                    入站格式错误：\(object["invalidInboundFrames"] == nil ? "不可用" : String(number("invalidInboundFrames")))
                    Socket 发送错误：\(object["socketSendErrors"] == nil ? "不可用" : String(number("socketSendErrors")))
                    Socket 接收错误：\(object["socketReceiveErrors"] == nil ? "不可用" : String(number("socketReceiveErrors")))
                    虚拟网卡写入失败包：\(object["packetFlowWriteErrors"] == nil ? "不可用" : String(number("packetFlowWriteErrors")))
                    HEV 发送：\(number("engineTransmittedPackets")) 包 / \(number("engineTransmittedBytes")) 字节
                    HEV 接收：\(number("engineReceivedPackets")) 包 / \(number("engineReceivedBytes")) 字节
                    加密 DNS 成功：\(object["dohSuccessfulQueries"] == nil ? "不可用" : String(number("dohSuccessfulQueries")))
                    加密 DNS 失败：\(object["dohFailedQueries"] == nil ? "不可用" : String(number("dohFailedQueries")))
                    收到 DNS 请求：\(number("dnsReceivedQueries")) 次
                    成功写回 DNS 应答：\(number("dnsWrittenReplies")) 次
                    DNS 应答写回失败：\(number("dnsWriteFailures")) 次
                    DNS 域名拦截：\(number("blockedDNSQueries")) 次
                    CNAME 别名拦截：\(number("blockedCNAMEQueries")) 次
                    IPv4 规则拦截：\(number("blockedIPv4Packets")) 包
                    TCP 端口数据包拦截：\(number("blockedTCPPackets")) 包
                    UDP 端口数据包拦截：\(number("blockedUDPPackets")) 包
                    SOCKS5 TCP 拒绝：\(number("blockedTCPPorts")) 次
                    SOCKS5 UDP 拒绝：\(number("blockedUDPPorts")) 次
                    """
                    finish(text, valid: true)
                }
            } catch {
                finish("读取统计失败：\(error.localizedDescription)")
            }
        }
    }

    // An explicit local probe, independent of NETunnelProviderSession messaging.
    func probePacketFlow() async -> String {
        guard manager?.connection.status == .connected else { return "请先连接 VPN" }
        return await Self.runLocalProbe()
    }

    nonisolated private static func runLocalProbe() async -> String {
        await withCheckedContinuation { continuation in
            let token = "AG3:" + UUID().uuidString
            let queue = DispatchQueue(label: "adguard.local.probe")
            let connection = NWConnection(host: "198.18.0.2", port: 53535, using: .udp)
            var finished = false
            var sent = false
            // All callbacks and the timeout execute on this serial queue.
            func finish(_ text: String) {
                guard !finished else { return }
                finished = true
                connection.stateUpdateHandler = nil
                connection.cancel()
                continuation.resume(returning: text)
            }
            connection.stateUpdateHandler = { state in
                guard !finished else { return }
                switch state {
                case .ready:
                    guard !sent else { return }
                    sent = true
                    connection.send(content: Data(token.utf8), completion: .contentProcessed { error in
                        if let error {
                            finish("本地探测发送失败：\(error.localizedDescription)")
                            return
                        }
                        guard !finished else { return }
                        connection.receiveMessage { data, _, _, error in
                            guard let data, error == nil,
                                  let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                                  object["nonce"] as? String == token,
                                  object["protocolVersion"] as? Int == 3 else {
                                finish("本地探测未收到有效扩展应答；不能确认拦截运行。")
                                return
                            }
                            func number(_ key: String) -> String {
                                (object[key] as? NSNumber)?.stringValue ?? "不可用"
                            }
                            finish("""
                            本地 PacketFlow 往返：成功（已收到匹配随机令牌）
                            模式：\(object["nativeEngineEnabled"] as? Bool == true ? "全局 TCP/UDP" : "选择性路由")
                            DNS 拦截：\(object["dnsFilteringEnabled"] as? Bool == true ? "开启" : "关闭")
                            DNS 预检选定上游：\(object["dnsUpstream"] as? String ?? "未知")
                            DNS 预检异常：\(object["dnsStartupFailure"] as? String ?? "")
                            已加载 IPv4：\(number("loadedIPv4Rules")) 条
                            已加载端口：\(number("loadedPortRules")) 条
                            IPv4 拦截：\(number("blockedIPv4Packets")) 包
                            TCP 端口拦截：\(number("blockedTCPPackets")) 包
                            UDP 端口拦截：\(number("blockedUDPPackets")) 包
                            DNS 拦截：\(number("blockedDNSQueries")) 次
                            DNS 收到请求：\(number("dnsReceivedQueries")) 次
                            DNS 上游成功：\(number("dohSuccessfulQueries")) 次
                            DNS 上游失败：\(number("dohFailedQueries")) 次
                            DNS 应答写回：\(number("dnsWrittenReplies")) 次
                            """)
                        }
                    })
                case .failed(let error):
                    finish("本地探测连接失败：\(error.localizedDescription)")
                case .cancelled:
                    finish("本地探测已取消")
                default: break
                }
            }
            queue.asyncAfter(deadline: .now() + 5) {
                finish("本地 PacketFlow 探测超时；尚不能确认扩展收发数据。")
            }
            connection.start(queue: queue)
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