import SwiftUI
import SafariServices

struct ContentView: View {
    @State private var filterURL = "https://raw.githubusercontent.com/StevenBlack/hosts/master/hosts"
    @State private var isLoading = false
    @State private var message = "内置基础域名规则已就绪"
    @State private var ruleCount = RuleEngine.starterRules().count
    @State private var sourceName = "内置规则"
    @State private var appGroupAvailable = false
    @State private var isEnabled = true
    @State private var isProtectionBusy = false
    @State private var dnsTestDomain = "doubleclick.net"
    @State private var dnsMessage = "输入域名可测试本地拦截与 DoH 查询"
    @State private var isDNSLoading = false
    @StateObject private var systemDNS = SystemDNSSettings()
    @Environment(\\.scenePhase) private var scenePhase

    var body: some View {
        NavigationStack {
            List {
                Section {
                    VStack(spacing: 14) {
                        ZStack {
                            Circle()
                                .fill(systemDNS.isEnabled ? Color.green.opacity(0.14) : Color.secondary.opacity(0.10))
                                .frame(width: 132, height: 132)
                            Image(systemName: systemDNS.isEnabled ? "shield.lefthalf.filled" : "shield")
                                .font(.system(size: 58, weight: .medium))
                                .foregroundStyle(systemDNS.isEnabled ? .green : .secondary)
                        }
                        Text(systemDNS.isEnabled ? "系统防护已开启" : "系统防护未开启")
                            .font(.title3.bold())
                        Text(systemDNS.status)
                            .font(.caption).foregroundStyle(.secondary)
                            .multilineTextAlignment(.center)
                        Button {
                            Task {
                                isProtectionBusy = true
                                if systemDNS.isEnabled || systemDNS.isConfigured {
                                    await systemDNS.removeConfiguration()
                                } else {
                                    await systemDNS.installAdGuardDNS()
                                }
                                await systemDNS.refresh()
                                isProtectionBusy = false
                            }
                        } label: {
                            HStack {
                                if isProtectionBusy { ProgressView().tint(.white) }
                                Text(isProtectionBusy ? "正在处理…" :
                                     (systemDNS.isEnabled || systemDNS.isConfigured ? "关闭保护" : "一键开启保护"))
                            }
                            .font(.headline)
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 12)
                        }
                        .buttonStyle(.borderedProminent)
                        .tint(systemDNS.isEnabled ? .red : .green)
                        .disabled(isProtectionBusy)
                        Text("首次开启时，iOS 会请求添加 DNS 配置，请在系统弹窗中允许。此功能使用系统加密 DNS，不是 VPN 隧道。")
                            .font(.caption2).foregroundStyle(.secondary)
                            .multilineTextAlignment(.center)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 12)
                }

                Section("规则状态") {
                    LabeledContent("已生成规则", value: "\(ruleCount)")
                    LabeledContent("规则来源", value: sourceName)
                    LabeledContent("共享容器", value: appGroupAvailable ? "可用" : "不可用（签名未授权）")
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
                            Text(isLoading ? "正在下载…" : "下载并应用规则")
                        }
                    }.disabled(isLoading || !filterURL.lowercased().hasPrefix("https://"))
                    Text("目前支持 hosts、简单的 ||域名^、@@||域名^ 例外及 domain##selector 基础 CSS 隐藏规则。复杂修饰符、脚本规则和高级例外优先级尚未支持。")
                        .font(.caption).foregroundStyle(.secondary)
                }

                Section("系统 DNS") {
                    Label(systemDNS.isEnabled ? "加密 DNS 正在运行" : "加密 DNS 未运行",
                          systemImage: systemDNS.isEnabled ? "checkmark.shield.fill" : "shield")
                        .foregroundStyle(systemDNS.isEnabled ? .green : .secondary)
                    Text("通过 iOS Network Extension 的 DNS Settings API 管理系统加密 DNS。当前使用 AdGuard 公共 DNS 服务；本地导入的自定义规则尚未注入该服务。")
                        .font(.caption2).foregroundStyle(.secondary)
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
                    }.disabled(isDNSLoading)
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
                    Text("Safari 内容拦截由 iOS 系统执行。首次使用请到 设置 → Safari → 扩展 手动开启 AdGuard。动态规则共享依赖 App Group entitlement 与正确签名配置。")
                        .font(.footnote).foregroundStyle(.secondary)
                }
            }
            .navigationTitle("AdGuard")
            .task {
                appGroupAvailable = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: RuleEngine.appGroup) != nil
                saveStarterRules()
                await systemDNS.refresh()
            }
            .onChange(of: scenePhase) { _ in
                Task { await systemDNS.refresh() }
            }
        }
    }

    private func saveStarterRules() {
        do {
            let rules = RuleEngine.starterRules()
            try RuleEngine.write(rules)
            try DNSFilterEngine.saveDomains(Set(RuleEngine.starterDomains))
            ruleCount = rules.count
            message = "基础域名规则已写入共享容器"
        } catch {
            message = "共享容器不可用：动态规则同步需要正确的 App Group 签名；Safari 扩展仍可尝试使用内置基础规则。详情：\(error.localizedDescription)"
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
            ruleCount = result.rules.count
            sourceName = url.host ?? "远程列表"
            message = "已导入 \(result.acceptedDomains) 个域名；忽略 \(result.ignoredLines) 行不支持内容"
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

    private func reloadSafari() {
        SFContentBlockerManager.reloadContentBlocker(withIdentifier: "com.example.adguardios.SafariBlocker") { error in
            DispatchQueue.main.async {
                if let error { message = "Safari 刷新失败：\(error.localizedDescription)" }
                else { message = "已通知 Safari 更新规则；请确认系统设置中已启用扩展" }
            }
        }
    }
}
