import SwiftUI
import SafariServices

struct ContentView: View {
    @State private var filterURL = ""
    @State private var isLoading = false
    @State private var message = "正在载入原 APK 规则"
    @State private var ruleCount = 0
    @State private var sourceName = "原 APK filter_15.txt"
    @State private var appGroupAvailable = false
    @State private var isEnabled = true
    @State private var isProtectionBusy = false
    @State private var experimentalIPv4Blocking = true
    @State private var dnsFilteringEnabled = false
    @State private var experimentalNativeEngine = false
    @State private var dnsTestDomain = ""
    @State private var dnsMessage = "输入域名可测试本地拦截与 DoH 查询"
    @State private var trafficStatsText = "启动 VPN 后可读取拦截统计"
    @State private var isDNSLoading = false
    @State private var upstreamTestRunning = false
    @State private var upstreamTestResult = "停止 VPN 后检查主程序能否访问加密 DNS"
    @State private var probeRunning = false
    @State private var probeResult = "用于确认 VPN 扩展是否实际收发数据包"
    @StateObject private var systemDNS = SystemDNSSettings()
    @StateObject private var packetTunnel = PacketTunnelController()
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        NavigationStack {
            List {
                Section {
                    VStack(spacing: 14) {
                        ZStack {
                            Circle()
                                .fill((systemDNS.isEnabled && packetTunnel.isConnected) ? Color.green.opacity(0.14) : Color.secondary.opacity(0.10))
                                .frame(width: 132, height: 132)
                            Image(systemName: (systemDNS.isEnabled && packetTunnel.isConnected) ? "shield.lefthalf.filled" : "shield")
                                .font(.system(size: 58, weight: .medium))
                                .foregroundStyle((systemDNS.isEnabled && packetTunnel.isConnected) ? .green : .secondary)
                        }
                        Text(systemDNS.isEnabled && packetTunnel.isConnected ? "VPN 与系统 DNS 已开启" : "防护未全部开启")
                            .font(.title3.bold())
                        Text(systemDNS.status)
                            .font(.caption).foregroundStyle(.secondary)
                            .multilineTextAlignment(.center)
                        Button {
                            Task {
                                isProtectionBusy = true
                                await systemDNS.refresh()
                                await packetTunnel.refresh()
                                if packetTunnel.isConnected && systemDNS.isEnabled {
                                    await packetTunnel.stop()
                                    await systemDNS.removeConfiguration()
                                    message = "已请求关闭 VPN 和系统 DNS；Safari 系统开关需手动关闭"
                                } else {
                                    if !dnsFilteringEnabled && !systemDNS.isConfigured { await systemDNS.installAdGuardDNS() }
                                    if !packetTunnel.isConnected { await packetTunnel.configureAndStart(experimentalIPv4Blocking: experimentalIPv4Blocking, experimentalNativeEngine: experimentalNativeEngine, dnsFilteringEnabled: dnsFilteringEnabled) }
                                    reloadSafari()
                                }
                                await systemDNS.refresh()
                                await packetTunnel.refresh()
                                isProtectionBusy = false
                            }
                        } label: {
                            HStack {
                                if isProtectionBusy { ProgressView().tint(.white) }
                                Text(isProtectionBusy ? "正在处理…" :
                                     (systemDNS.isEnabled && packetTunnel.isConnected ? "一键关闭 VPN 与 DNS" : "一键开启防护"))
                            }
                            .font(.headline)
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 12)
                        }
                        .buttonStyle(.borderedProminent)
                        .tint(systemDNS.isEnabled && packetTunnel.isConnected ? .red : .green)
                        .disabled(isProtectionBusy)
                        Text("首次需授权 VPN、系统 DNS 并手动启用 Safari 扩展。开启时自动刷新 Safari；关闭 Safari 仍需系统设置。")
                            .font(.caption2).foregroundStyle(.secondary)
                            .multilineTextAlignment(.center)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 12)
                }

                Section("防护状态") {
                    LabeledContent("VPN", value: packetTunnel.status)
                    LabeledContent("系统 DNS", value: systemDNS.status)
                    if packetTunnel.isConnected || systemDNS.isConfigured {
                        Button("关闭 VPN 与 DNS") {
                            Task {
                                await packetTunnel.stop()
                                await systemDNS.removeConfiguration()
                            }
                        }.disabled(isProtectionBusy)
                    }
                }
                Section("规则状态") {
                    LabeledContent("应用内测试域名数", value: "\(ruleCount)")
                    LabeledContent("规则来源", value: sourceName)
                    LabeledContent("规则存储", value: appGroupAvailable ? "共享规则可用" : "本机独立存储")
                    Text(message).font(.caption).foregroundStyle(.secondary)
                    Button("重新载入 Safari 拦截器") { reloadSafari() }
                }

                Section("导入过滤列表") {
                    TextField("过滤列表 HTTPS 地址", text: $filterURL)
                        .textInputAutocapitalization(.never)
                        .keyboardType(.URL)
                        .autocorrectionDisabled()
                    Button {
                        Task { await downloadFilter() }
                    } label: {
                        HStack {
                            if isLoading { ProgressView() }
                            Text(isLoading ? "正在下载…" : "下载至应用内测试")
                        }
                    }.disabled(isLoading || !filterURL.lowercased().hasPrefix("https://"))
                    Text(appGroupAvailable
                         ? "支持 hosts、简单的 ||域名^、@@||域名^ 例外及 domain##selector CSS 规则。"
                         : "无共享容器模式：导入规则保存在本 App 内，供应用内 DNS 测试使用；Safari 扩展继续使用安装包内置规则，导入列表不会自动同步到 Safari。复杂修饰符与脚本规则尚未支持。")
                        .font(.caption).foregroundStyle(.secondary)
                }

                Section("VPN 隧道") {
                    Toggle("原始 DNS 域名拦截（实验性）", isOn: $dnsFilteringEnabled)
                        .disabled(packetTunnel.isConnected || packetTunnel.isBusy || isProtectionBusy)
                    Text("可单独启用或与 IPv4 拦截组合；不需要全局转发。关闭时保留系统 DNS。")
                        .font(.caption).foregroundStyle(.secondary)
                    Toggle("实验性全局 TCP / UDP 转发", isOn: $experimentalNativeEngine)
                        .disabled(packetTunnel.isConnected || packetTunnel.isBusy || isProtectionBusy)
                    Text("仅用于测试，默认关闭。可能导致网络中断，出现异常请立即停止 VPN。可与实验性 IPv4 地址拦截同时启用。")
                        .font(.caption).foregroundStyle(.secondary)
                    Toggle("原始 IPv4 拦截（实验性）", isOn: $experimentalIPv4Blocking)
                        .disabled(packetTunnel.isConnected || packetTunnel.isBusy || isProtectionBusy)
                    Text("关闭全局转发和 DNS 域名拦截、仅开启此项时，VPN 只接管原 APK 列出的 IPv4 目标地址，不接管系统 DNS，不启动 HEV。两项同时开启则测试全局转发及 IPv4 拦截。原版匹配语义尚未确认；异常时请停止 VPN。")
                        .font(.caption).foregroundStyle(.secondary)
                    Label(packetTunnel.status,
                          systemImage: packetTunnel.isConnected ? "lock.shield.fill" : "network")
                        .foregroundStyle(packetTunnel.isConnected ? .green : .secondary)
                    Button {
                        Task {
                            if packetTunnel.isConnected {
                                await packetTunnel.stop()
                            } else {
                                await packetTunnel.configureAndStart(experimentalIPv4Blocking: experimentalIPv4Blocking, experimentalNativeEngine: experimentalNativeEngine, dnsFilteringEnabled: dnsFilteringEnabled)
                            }
                        }
                    } label: {
                        HStack {
                            if packetTunnel.isBusy { ProgressView() }
                            Text(packetTunnel.isBusy ? "正在处理…" : (packetTunnel.isConnected ? "停止 VPN" : "配置并启动 VPN"))
                        }
                        .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(packetTunnel.isConnected ? .red : .blue)
                    .disabled(packetTunnel.isBusy)
                    Text("DNS 拦截开启时接管虚拟 IPv4 DNS 地址的 UDP/53 查询，使用原 APK 域名规则和 Cloudflare DoH。全局转发开启时执行端口拦截；关闭时未命中 IPv4 路由的流量不经过隧道。暂不支持 DNS-over-TCP、IPv6 扩展头和分片 DNS 包。")
                        .font(.caption).foregroundStyle(.secondary)
                    Text("首次启动需要 iOS 授权添加 VPN 配置。若签名没有 Apple 授权的 packet-tunnel-provider 权限，系统会拒绝启动。")
                        .font(.caption2).foregroundStyle(.secondary)
                }

                Section("VPN 拦截与流量统计") {
                    Button(probeRunning ? "正在探测…" : "验证 VPN 实际收发") {
                        Task {
                            probeRunning = true
                            probeResult = await packetTunnel.probePacketFlow()
                            probeRunning = false
                        }
                    }
                    .disabled(probeRunning || !packetTunnel.isConnected)
                    Text(probeResult).font(.caption.monospaced()).textSelection(.enabled)
                    Button("刷新隧道统计") {
                        Task { trafficStatsText = await packetTunnel.fetchTrafficStats() }
                    }
                    .disabled(!packetTunnel.isConnected || packetTunnel.isBusy)
                    Text(trafficStatsText)
                        .font(.caption.monospaced())
                        .textSelection(.enabled)
                        .task(id: packetTunnel.isConnected) {
                            guard packetTunnel.isConnected else {
                                trafficStatsText = "启动 VPN 后可读取拦截统计"
                                return
                            }
                            while !Task.isCancelled {
                                trafficStatsText = await packetTunnel.fetchTrafficStats()
                                do {
                                    try await Task.sleep(nanoseconds: 3_000_000_000)
                                } catch {
                                    break
                                }
                            }
                        }
                    Text("统计每 3 秒自动刷新。IPv4 拦截计数为实际匹配的数据包数量，不是独立连接数量；HEV 未启用时其统计不可用。")
                        .font(.caption2).foregroundStyle(.secondary)
                }

                Section("系统 DNS") {
                    Label(systemDNS.isEnabled ? "加密 DNS 正在运行" : "加密 DNS 未运行",
                          systemImage: systemDNS.isEnabled ? "checkmark.shield.fill" : "shield")
                        .foregroundStyle((systemDNS.isEnabled && packetTunnel.isConnected) ? .green : .secondary)
                    Text("通过 iOS Network Extension 的 DNS Settings API 管理系统加密 DNS。当前使用 AdGuard 公共 DNS 服务；本地导入的自定义规则尚未注入该服务。")
                        .font(.caption2).foregroundStyle(.secondary)
                }

                Section("加密 DNS 连通性对照") {
                    Button(upstreamTestRunning ? "正在检测…" : "测试主程序 DNS 上游") {
                        Task {
                            upstreamTestRunning = true
                            upstreamTestResult = await Self.testUpstreams()
                            upstreamTestRunning = false
                        }
                    }
                    .disabled(upstreamTestRunning || packetTunnel.isConnected || packetTunnel.isBusy)
                    Text(upstreamTestResult).font(.caption.monospaced()).textSelection(.enabled)
                    Text("请先停止 VPN。仅发送 example.com 的固定测试请求，不改变系统 DNS 或过滤规则。")
                        .font(.caption).foregroundStyle(.secondary)
                }

                Section("DNS 防护测试（应用内）") {
                    TextField("输入域名，例如 example.com", text: $dnsTestDomain)
                        .textInputAutocapitalization(.never)
                        .keyboardType(.URL)
                        .autocorrectionDisabled()
                    Button {
                        Task { await runDNSLookup() }
                    } label: {
                        HStack {
                            if isDNSLoading { ProgressView() }
                            Text(isDNSLoading ? "正在查询…" : "检查拦截并进行 DoH 查询")
                        }
                    }.disabled(isDNSLoading || dnsTestDomain.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    Text(dnsMessage).font(.caption).foregroundStyle(.secondary)
                    Text("这是应用内 DNS 检测工具，尚未接管 iPhone 系统 DNS，也不会自动过滤其他 App 流量。")
                        .font(.caption2).foregroundStyle(.secondary)
                }

                Section("后续开发") {
                    Label("DNS / DoH / DoT 防护", systemImage: "network")
                    Label("Network Extension 系统级过滤", systemImage: "lock.shield")
                    Label("完整 AdGuard 规则兼容", systemImage: "line.3.horizontal.decrease.circle")
                }

                Section {
                    Text("无共享容器运行方式：Safari 内容拦截由扩展安装包内的 BlockerRules.json 提供固定基础规则；App 内导入的列表仅用于本 App 的 DNS 测试，不会传入 Safari。首次使用请到 设置 → Safari → 扩展 手动开启 AdGuard。")
                        .font(.footnote).foregroundStyle(.secondary)
                }
            }
            .navigationTitle("AdGuard")
            .task {
                appGroupAvailable = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: RuleEngine.appGroup) != nil
                loadOriginalRules()
                await systemDNS.refresh()
                await packetTunnel.refresh()
            }
            .onChange(of: scenePhase) { _ in
                Task {
                    await systemDNS.refresh()
                    await packetTunnel.refresh()
                }
            }
        }
    }

    private func loadOriginalRules() {
        do {
            guard let url = Bundle.main.url(forResource: "filter_15", withExtension: "txt") ?? Bundle.main.url(forResource: "filter_15", withExtension: "txt", subdirectory: "Resources") else {
                throw NSError(domain: "AdGuard", code: 3, userInfo: [NSLocalizedDescriptionKey: "缺少原 APK 规则文件"])
            }
            let text = try String(contentsOf: url, encoding: .utf8)
            let result = RuleEngine.build(from: text)
            guard !result.domains.isEmpty else {
                throw NSError(domain: "AdGuard", code: 4, userInfo: [NSLocalizedDescriptionKey: "原 APK 域名规则为空"])
            }
            try DNSFilterEngine.saveDomains(result.domains)
            ruleCount = result.domains.count
            sourceName = "原 APK filter_15.txt"
            message = "已载入原 APK 域名规则；网络规则由 VPN 单独处理"
        } catch {
            message = "本地规则保存失败：\(error.localizedDescription)"
        }
    }

    @MainActor
    private func downloadFilter() async {
        guard let url = URL(string: filterURL) else { return }
        isLoading = true
        defer { isLoading = false }
        do {
            var request = URLRequest(url: url)
            request.timeoutInterval = 30
            let (data, response) = try await URLSession.shared.data(for: request)
            guard (response as? HTTPURLResponse)?.statusCode == 200,
                  let text = String(data: data, encoding: .utf8) else {
                throw URLError(.badServerResponse)
            }
            let result = RuleEngine.build(from: text)
            guard !result.rules.isEmpty else {
                throw NSError(domain: "AdGuard", code: 2,
                              userInfo: [NSLocalizedDescriptionKey: "没有识别到可用的域名规则"])
            }
            try RuleEngine.write(result.rules)
            try DNSFilterEngine.saveDomains(result.domains)
            ruleCount = result.domains.count
            sourceName = url.host ?? "远程列表"
            message = appGroupAvailable
                ? "已导入 \(result.acceptedDomains) 条规则；忽略 \(result.ignoredLines) 行"
                : "已在本 App 保存 \(result.acceptedDomains) 条规则；Safari 仍使用内置规则。忽略 \(result.ignoredLines) 行"
            reloadSafari()
        } catch {
            message = "导入失败：\(error.localizedDescription)"
        }
    }


    @MainActor
    private func runDNSLookup() async {
        isDNSLoading = true
        defer { isDNSLoading = false }
        do {
            let result = try await DNSOverHTTPSClient.lookup(dnsTestDomain)
            switch result.verdict {
            case .blocked:
                dnsMessage = "已拦截：\(result.hostname) 命中本地域名规则"
            case .resolved(let addresses):
                dnsMessage = "未命中拦截规则。\(result.hostname) → \(addresses.joined(separator: ", "))"
            case .noAnswer:
                dnsMessage = "未命中拦截规则，但 DNS 没有返回 A/AAAA 记录"
            }
        } catch {
            dnsMessage = "DNS 检测失败：\(error.localizedDescription)"
        }
    }

    nonisolated private static func testUpstreams() async -> String {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 6
        config.timeoutIntervalForResource = 8
        config.waitsForConnectivity = false
        let session = URLSession(configuration: config)
        defer { session.invalidateAndCancel() }
        let query = Data([0x41, 0x47, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0,
                          7, 101, 120, 97, 109, 112, 108, 101,
                          3, 99, 111, 109, 0, 0, 1, 0, 1])
        let endpoints = ["https://1.1.1.1/dns-query",
                         "https://1.0.0.1/dns-query",
                         "https://cloudflare-dns.com/dns-query",
                         "https://dns.google/dns-query",
                         "https://unfiltered.adguard-dns.com/dns-query"]
        return await withTaskGroup(of: (Int, String).self) { group in
            for (index, endpoint) in endpoints.enumerated() {
                group.addTask {
                    guard let url = URL(string: endpoint) else { return (index, "无效地址") }
                    var request = URLRequest(url: url)
                    request.httpMethod = "POST"
                    request.httpBody = query
                    request.setValue("application/dns-message", forHTTPHeaderField: "Content-Type")
                    request.setValue("application/dns-message", forHTTPHeaderField: "Accept")
                    do {
                        let (data, response) = try await session.data(for: request)
                        guard let http = response as? HTTPURLResponse,
                              http.statusCode == 200, http.url == url,
                              http.mimeType?.lowercased() == "application/dns-message",
                              data.count >= 12, data[0] == query[0], data[1] == query[1],
                              data[2] & 0x80 != 0, data[3] & 0x0f == 0,
                              data[6] != 0 || data[7] != 0 else {
                            return (index, endpoint + "：无有效应答")
                        }
                        return (index, endpoint + "：成功")
                    } catch {
                        let e = error as NSError
                        return (index, endpoint + "：" + e.domain + "/" + String(e.code) + " " + e.localizedDescription)
                    }
                }
            }
            var results: [(Int, String)] = []
            for await result in group { results.append(result) }
            return results.sorted { $0.0 < $1.0 }.map { $0.1 }.joined(separator: "\n")
        }
    }

    private func reloadSafari() {
        SFContentBlockerManager.reloadContentBlocker(withIdentifier: "com.example.adguardios.SafariBlocker") { error in
            DispatchQueue.main.async {
                if let error { message = "Safari 刷新失败：\(error.localizedDescription)" }
                else { message = "已通知 Safari 更新规则；请确认系统设置中已启用扩展" }
            }
        }
    }
}
