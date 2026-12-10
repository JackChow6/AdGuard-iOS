import SwiftUI

private struct Feature: Identifiable {
    let id = UUID()
    let symbol: String
    let title: String
    let detail: String
}

struct ContentView: View {
    private let features = [
        Feature(symbol: "hand.raised.fill", title: "广告与跟踪器拦截", detail: "过滤规则引擎尚未接入"),
        Feature(symbol: "network", title: "DNS 保护", detail: "DNS 代理与协议实现尚未接入"),
        Feature(symbol: "shield.lefthalf.filled", title: "系统级保护", detail: "Network Extension 尚未接入"),
        Feature(symbol: "list.bullet.rectangle", title: "过滤规则", detail: "规则下载、解析和更新尚未接入")
    ]

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 22) {
                    VStack(spacing: 10) {
                        Image(systemName: "shield.lefthalf.filled")
                            .font(.system(size: 52))
                            .foregroundStyle(.tint)
                        Text("AdGuard")
                            .font(.largeTitle.bold())
                        Text("iOS 原生重实现工程")
                            .foregroundStyle(.secondary)
                        Label("保护尚未启用", systemImage: "pause.circle.fill")
                            .font(.subheadline.weight(.semibold))
                            .padding(.horizontal, 14)
                            .padding(.vertical, 9)
                            .background(.orange.opacity(0.12), in: Capsule())
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 24)

                    VStack(alignment: .leading, spacing: 12) {
                        Text("功能模块").font(.headline)
                        ForEach(features) { feature in
                            HStack(spacing: 14) {
                                Image(systemName: feature.symbol)
                                    .font(.title3)
                                    .frame(width: 30)
                                    .foregroundStyle(.tint)
                                VStack(alignment: .leading, spacing: 3) {
                                    Text(feature.title).font(.body.weight(.semibold))
                                    Text(feature.detail)
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                                Spacer()
                                Image(systemName: "clock")
                                    .foregroundStyle(.tertiary)
                            }
                            .padding(14)
                            .background(.thinMaterial, in: RoundedRectangle(cornerRadius: 14))
                        }
                    }

                    Text("这是可编译的 UI 起始工程，不代表原版功能已经移植。Android 二进制和原生库不能直接在 iOS 上运行，相关模块需要逐项重新实现。")
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .padding()
            }
            .navigationTitle("首页")
        }
    }
}
