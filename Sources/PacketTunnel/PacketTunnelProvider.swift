import Foundation
import NetworkExtension
import Network
import Security
import Darwin

/// Packet tunnel with DNS-only default routing. HEV can be started experimentally,
/// but full-device routes remain deliberately disabled until end-to-end validation.
final class PacketTunnelProvider: NEPacketTunnelProvider {
    // Numeric endpoints avoid recursive lookup. DoT uses a verified TLS name
    // separate from its numeric connection address. All servers are unfiltered.
    private enum EncryptedUpstream: Equatable {
        case doh(URL)
        case dot(String, String)

        var label: String {
            switch self {
            case .doh(let url): return "DoH " + (url.host ?? url.absoluteString)
            case .dot(let ip, let name): return "DoT " + name + " (" + ip + ")"
            }
        }
    }
    private let upstreams: [EncryptedUpstream] = [
        .doh(URL(string: "https://1.1.1.1/dns-query")!),
        .dot("94.140.14.140", "unfiltered.adguard-dns.com"),
        .dot("8.8.8.8", "dns.google"),
        .doh(URL(string: "https://1.0.0.1/dns-query")!),
        .dot("94.140.14.141", "unfiltered.adguard-dns.com"),
        .doh(URL(string: "https://[2606:4700:4700::1111]/dns-query")!)
    ]
    private var preferredUpstream: EncryptedUpstream?
    private var dnsStartupFailure: String?
    private var dnsFilteringRequested = false
    private lazy var dohSession: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.urlCache = nil
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        config.timeoutIntervalForRequest = 3
        config.timeoutIntervalForResource = 4
        config.waitsForConnectivity = false
        return URLSession(configuration: config)
    }()
    private var blockedDomains = Set<String>()
    private var allowedDomains = Set<String>()
    private var originalNetworkPorts = Set<UInt16>()
    private var originalNetworkIPv4 = Set<String>()
    private var stopped = false
    private var originalRuleText = ""
    private var engineController: TunnelEngineController?
    private var nativeEngineEnabled = false
    private var experimentalIPv4Blocking = false
    private var dnsFilteringEnabled = false
    // Selective IPv4 interception does not depend on DNS or the HEV engine.
    private var ipv4OnlyMode: Bool { experimentalIPv4Blocking && !nativeEngineEnabled && !dnsFilteringEnabled }
    private let ruleStatsQueue = DispatchQueue(label: "adguard.rule.stats")
    private var blockedDNSQueries: UInt64 = 0
    private var blockedCNAMEQueries: UInt64 = 0
    private var blockedIPv4Packets: UInt64 = 0
    private var blockedTCPPackets: UInt64 = 0
    private var blockedUDPPackets: UInt64 = 0
    private var dohSuccessfulQueries: UInt64 = 0
    private var dohFailedQueries: UInt64 = 0
    private var dnsReceivedQueries: UInt64 = 0
    private var dnsWrittenReplies: UInt64 = 0
    private var dnsWriteFailures: UInt64 = 0

    private func recordRuleHit(_ kind: String) {
        ruleStatsQueue.sync {
            switch kind {
            case "dns": blockedDNSQueries &+= 1
            case "cname": blockedCNAMEQueries &+= 1
            case "ipv4": blockedIPv4Packets &+= 1
            case "tcpPacket": blockedTCPPackets &+= 1
            case "udpPacket": blockedUDPPackets &+= 1
            case "dohSuccess": dohSuccessfulQueries &+= 1
            case "dohFailure": dohFailedQueries &+= 1
            case "dnsReceived": dnsReceivedQueries &+= 1
            case "dnsWritten": dnsWrittenReplies &+= 1
            case "dnsWriteFailure": dnsWriteFailures &+= 1
            default: break
            }
        }
    }

    private func ruleStatsSnapshot() -> [String: UInt64] {
        ruleStatsQueue.sync {
            ["blockedDNSQueries": blockedDNSQueries,
             "blockedCNAMEQueries": blockedCNAMEQueries,
             "blockedIPv4Packets": blockedIPv4Packets,
             "blockedTCPPackets": blockedTCPPackets,
             "blockedUDPPackets": blockedUDPPackets,
             "dohSuccessfulQueries": dohSuccessfulQueries,
             "dohFailedQueries": dohFailedQueries,
             "dnsReceivedQueries": dnsReceivedQueries,
             "dnsWrittenReplies": dnsWrittenReplies,
             "dnsWriteFailures": dnsWriteFailures]
        }
    }

    override func startTunnel(options: [String: NSObject]?,
                              completionHandler: @escaping (Error?) -> Void) {
        stopped = false
        guard loadOriginalRules() else {
            completionHandler(NSError(domain: "AdGuardPacketTunnel", code: 1002,
                                      userInfo: [NSLocalizedDescriptionKey:
                                        "未能从扩展包读取 APK 原始 DNS 规则文件 filter_15.txt，已阻止启动以免出现无规则保护。"]))
            return
        }

        let saved = (protocolConfiguration as? NETunnelProviderProtocol)?.providerConfiguration
        nativeEngineEnabled = (options?["experimentalNativeEngine"] as? NSNumber ?? saved?["experimentalNativeEngine"] as? NSNumber)?.boolValue == true
        experimentalIPv4Blocking = (options?["experimentalIPv4Blocking"] as? NSNumber ?? saved?["experimentalIPv4Blocking"] as? NSNumber)?.boolValue == true
        dnsFilteringEnabled = (options?["dnsFilteringEnabled"] as? NSNumber ?? saved?["dnsFilteringEnabled"] as? NSNumber)?.boolValue ?? !(experimentalIPv4Blocking && !nativeEngineEnabled)
        dnsFilteringRequested = dnsFilteringEnabled
        dnsStartupFailure = nil
        preferredUpstream = nil
        if dnsFilteringEnabled { _ = dohSession }
        if !dnsFilteringEnabled {
            // No synthetic DNS or upstream preflight when DNS filtering is off.
            startVerifiedTunnel(options: options, completionHandler: completionHandler)
            return
        }
        // Verify encrypted DNS connectivity before installing routes. A failing
        // upstream must not leave the device with an unusable DNS tunnel.
        Task {
            do {
                try await verifyUpstreamDNS()
                guard !stopped else { throw URLError(.cancelled) }
                startVerifiedTunnel(options: options, completionHandler: completionHandler)
            } catch {
                guard !stopped else { completionHandler(URLError(.cancelled)); return }
                dnsStartupFailure = error.localizedDescription
                if experimentalIPv4Blocking && !nativeEngineEnabled {
                    // Keep the verified selective IP protection, but explicitly
                    // report that DNS is OFF and never install synthetic DNS.
                    dnsFilteringEnabled = false
                    startVerifiedTunnel(options: options, completionHandler: completionHandler)
                } else {
                    completionHandler(NSError(domain: "AdGuardPacketTunnel", code: 1003,
                        userInfo: [NSLocalizedDescriptionKey: "加密 DNS 上游预检失败，未接管系统网络：\(error.localizedDescription)"]))
                }
            }
        }
    }

    private func verifyUpstreamDNS() async throws {
        // A fixed A query for example.com, which is not in the bundled domain rules.
        let query = Data([0x41, 0x47, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0,
                          7, 101, 120, 97, 109, 112, 108, 101,
                          3, 99, 111, 109, 0, 0, 1, 0, 1])
        let response = try await forwardDoH(query, remember: true)
        guard response[3] & 0x0f == 0, read16(response, 6) > 0 else {
            throw URLError(.dnsLookupFailed)
        }
    }

    private func startVerifiedTunnel(options: [String: NSObject]?,
                                     completionHandler: @escaping (Error?) -> Void) {
        if nativeEngineEnabled {
            let controller = TunnelEngineController(ruleText: originalRuleText)
            engineController = controller
            controller.prepare(flow: packetFlow) { [weak self] result in
                guard let self, !self.stopped else { return }
                switch result {
                case .failure(let error):
                    self.engineController = nil
                    completionHandler(error)
                case .success:
                    controller.startPrepared(onUnexpectedExit: { [weak self] error in
                        self?.cancelTunnelWithError(error)
                    }) { startResult in
                        guard !self.stopped else {
                            controller.stopEngine {}
                            return
                        }
                        switch startResult {
                        case .failure(let error):
                            self.engineController = nil
                            completionHandler(error)
                        case .success:
                            self.applyTunnelSettings(options: options, completionHandler: completionHandler)
                        }
                    }
                }
            }
            return
        }
        applyTunnelSettings(options: options, completionHandler: completionHandler)
    }

    private func applyTunnelSettings(options: [String: NSObject]?,
                                     completionHandler: @escaping (Error?) -> Void) {
        let settings = NEPacketTunnelNetworkSettings(tunnelRemoteAddress: "127.0.0.1")
        let ipv4 = NEIPv4Settings(addresses: ["198.18.0.1"], subnetMasks: ["255.255.255.255"])
        ipv4.includedRoutes = [NEIPv4Route(destinationAddress: "198.18.0.2",
                                            subnetMask: "255.255.255.255")]
        if nativeEngineEnabled {
            // Explicit experimental mode only: route all IPv4 traffic through PacketFlow.
            ipv4.includedRoutes = [NEIPv4Route.default()] + (ipv4.includedRoutes ?? [])
        }
        // Explicit opt-in only: interpret original IPv4 literals as destination addresses.
        // This experimental interpretation has not been verified against the Android engine.
        if experimentalIPv4Blocking && !nativeEngineEnabled {
            ipv4.includedRoutes = (ipv4.includedRoutes ?? []) + originalNetworkIPv4.sorted().map {
                NEIPv4Route(destinationAddress: $0, subnetMask: "255.255.255.255")
            }
        }
        settings.ipv4Settings = ipv4

        if nativeEngineEnabled {
        let ipv6 = NEIPv6Settings(addresses: ["fd00:adad::1"], networkPrefixLengths: [64])
        ipv6.includedRoutes = [NEIPv6Route(destinationAddress: "fd00:adad::2",
                                            networkPrefixLength: 128)]
        if nativeEngineEnabled {
            // Explicit experimental mode only: route all IPv6 traffic through PacketFlow.
            ipv6.includedRoutes = [NEIPv6Route.default()] + (ipv6.includedRoutes ?? [])
        }
        settings.ipv6Settings = ipv6

        }
        if dnsFilteringEnabled {
        // A single IPv4 resolver can answer A and AAAA queries. Avoid introducing
        // an IPv6 tunnel route in selective DNS mode.
        let dns = NEDNSSettings(servers: ["198.18.0.2"])
        dns.matchDomains = [""]
        settings.dnsSettings = dns
        }
        settings.mtu = 1500

        setTunnelNetworkSettings(settings) { [weak self] error in
            guard let self else { completionHandler(error); return }
            if let error {
                if let controller = self.engineController {
                    controller.stopEngine {
                        self.engineController = nil
                        completionHandler(error)
                    }
                } else { completionHandler(error) }
                return
            }
            completionHandler(nil)
            self.readPackets()
        }
    }


    override func handleAppMessage(_ messageData: Data,
                                   completionHandler: ((Data?) -> Void)? = nil) {
        guard let reply = completionHandler else { return }
        guard let message = try? JSONSerialization.jsonObject(with: messageData) as? [String: String] else {
            reply(Data("{\"error\":\"invalid request\"}".utf8))
            return
        }
        if message["command"] == "ping" {
            // Independent of the HEV lifecycle and bridge queues.
            reply(Data("{\"alive\":true,\"protocolVersion\":2}".utf8))
            return
        }
        guard message["command"] == "stats" else {
            reply(Data("{\"error\":\"unknown command\"}".utf8))
            return
        }
        var base: [String: Any] = ["nativeEngineEnabled": nativeEngineEnabled,
                                   "protocolVersion": 2,
                                   "nativeStatsAvailable": false,
                                   "ipv4OnlyMode": ipv4OnlyMode,
                                   "dnsFilteringEnabled": dnsFilteringEnabled,
                                   "dnsFilteringRequested": dnsFilteringRequested,
                                   "dnsStartupFailure": dnsStartupFailure ?? "",
                                   "dnsUpstream": preferredUpstream?.label ?? "",
                                   "loadedIPv4Rules": originalNetworkIPv4.count,
                                   "loadedPortRules": originalNetworkPorts.count]
        for (key, value) in ruleStatsSnapshot() { base[key] = value }
        guard let controller = engineController else {
            base["engineRunning"] = false
            reply(try? JSONSerialization.data(withJSONObject: base))
            return
        }

        // Always return base counters if a forwarding queue is overloaded.
        // Avoid invoking the native C statistics API from this diagnostic path.
        let baseline = base
        let lock = NSLock()
        var replied = false
        func finish(_ value: [String: Any]) {
            lock.lock()
            guard !replied else { lock.unlock(); return }
            replied = true
            lock.unlock()
            reply((try? JSONSerialization.data(withJSONObject: value))
                  ?? Data("{\"error\":\"statistics serialization failed\"}".utf8))
        }
        DispatchQueue.global(qos: .userInitiated).asyncAfter(deadline: .now() + 2) {
            var partial = baseline
            partial["statisticsPartial"] = true
            finish(partial)
        }
        controller.bridgeStats { bridge in
            controller.portPolicyStats { ports in
                var result = baseline
                result["engineRunning"] = bridge != nil
                result["blockedTCPPorts"] = ports.blockedTCP
                result["blockedUDPPorts"] = ports.blockedUDP
                if let bridge {
                    result["packetsToEngine"] = bridge.toEnginePackets
                    result["bytesToEngine"] = bridge.toEngineBytes
                    result["packetsFromEngine"] = bridge.fromEnginePackets
                    result["bytesFromEngine"] = bridge.fromEngineBytes
                    result["bridgeDroppedPackets"] = bridge.droppedPackets
                    result["invalidOutboundFrames"] = bridge.invalidOutboundFrames
                    result["invalidInboundFrames"] = bridge.invalidInboundFrames
                    result["socketSendErrors"] = bridge.socketSendErrors
                    result["socketReceiveErrors"] = bridge.socketReceiveErrors
                    result["packetFlowWriteErrors"] = bridge.packetFlowWriteErrors
                }
                finish(result)
            }
        }
    }

    override func stopTunnel(with reason: NEProviderStopReason,
                             completionHandler: @escaping () -> Void) {
        stopped = true
        if let controller = engineController {
            controller.stopEngine {
                self.engineController = nil
                completionHandler()
            }
        } else {
            completionHandler()
        }
    }

    private func loadOriginalRules() -> Bool {
        guard let url = Bundle.main.url(forResource: "filter_15", withExtension: "txt"),
              let text = try? String(contentsOf: url, encoding: .utf8) else {
            blockedDomains = []
            return false
        }
        originalRuleText = text
        var parsed = Set<String>()
        var exceptions = Set<String>()
        var ports = Set<UInt16>()
        var addresses = Set<String>()
        var unsupportedNetworkRules = 0
        for rawLine in text.split(whereSeparator: \.isNewline) {
            let original = rawLine.trimmingCharacters(in: .whitespacesAndNewlines)
            if original.hasSuffix("$network") {
                if original.hasPrefix("*:"),
                   let port = UInt16(original.dropFirst(2).dropLast("$network".count)), port > 0 {
                    ports.insert(port)
                } else if original.hasPrefix("*:") {
                    let address = String(original.dropFirst(2).dropLast("$network".count))
                    var binary = in_addr()
                    if address.withCString({ inet_pton(AF_INET, $0, &binary) }) == 1 {
                        addresses.insert(address)
                    } else {
                        unsupportedNetworkRules += 1
                    }
                } else {
                    unsupportedNetworkRules += 1
                }
                continue
            }
            let exception = original.hasPrefix("@@")
            let line = exception ? String(original.dropFirst(2)) : original
            guard line.hasPrefix("||"), line.hasSuffix("^"),
                  !line.contains("$"), !line.contains("*") else { continue }
            let host = String(line.dropFirst(2).dropLast()).lowercased()
            guard !host.isEmpty, host.split(separator: ".").count >= 2,
                  host.unicodeScalars.allSatisfy({
                      CharacterSet(charactersIn: "abcdefghijklmnopqrstuvwxyz0123456789-.").contains($0)
                  }) else { continue }
            if exception { exceptions.insert(host) } else { parsed.insert(host) }
        }
        originalNetworkPorts = ports
        originalNetworkIPv4 = addresses
        NSLog("Original APK network audit: %d unique numeric ports, %d unique IPv4 addresses, %d unsupported network rules; global enforcement disabled", ports.count, addresses.count, unsupportedNetworkRules)
        blockedDomains = parsed
        allowedDomains = exceptions
        return !parsed.isEmpty
    }

    private func readPackets() {
        guard !stopped else { return }
        packetFlow.readPackets { [weak self] packets, protocols in
            guard let self, !self.stopped else { return }
            var forwardedPackets = [Data]()
            var forwardedProtocols = [NSNumber]()
            forwardedPackets.reserveCapacity(packets.count)
            forwardedProtocols.reserveCapacity(protocols.count)
            for (packet, proto) in zip(packets, protocols) {
                if self.handleLocalProbe(packet, family: proto.int32Value) {
                    continue
                } else if self.dnsFilteringEnabled && self.isSyntheticDNS(packet: packet, protocolNumber: proto.int32Value) {
                    Task { await self.process(packet: packet, protocolNumber: proto.int32Value) }
                } else if self.experimentalIPv4Blocking && self.matchesOriginalIPv4(packet, family: proto.int32Value) {
                    self.recordRuleHit("ipv4")
                    continue
                } else if self.nativeEngineEnabled {
                    if let match = OriginalPortPolicy.packetMatch(packet, family: proto.int32Value, ports: self.originalNetworkPorts) {
                        self.recordRuleHit(match == .tcp ? "tcpPacket" : "udpPacket")
                        continue
                    }
                    forwardedPackets.append(packet)
                    forwardedProtocols.append(proto)
                }
            }
            if !forwardedPackets.isEmpty {
                self.engineController?.forwardPackets(forwardedPackets, protocols: forwardedProtocols)
            }
            self.readPackets()
        }
    }

    // Only accept the fixed local diagnostic endpoint and exact random-token format.
    // Never forward these datagrams to the Internet or count them as blocked rules.
    private func handleLocalProbe(_ packet: Data, family: Int32) -> Bool {
        guard family == AF_INET, let udp = parseUDP(packet: packet, protocolNumber: family),
              udp.destinationAddress == Data([198, 18, 0, 2]), udp.destinationPort == 53535 else { return false }
        guard udp.payload.count == 40,
              let request = String(data: udp.payload, encoding: .ascii),
              request.hasPrefix("AG3:"),
              UUID(uuidString: String(request.dropFirst(4))) != nil else { return true }
        let stats = ruleStatsSnapshot()
        let reply: [String: Any] = [
            "nonce": request, "protocolVersion": 3, "ipv4OnlyMode": ipv4OnlyMode,
            "nativeEngineEnabled": nativeEngineEnabled, "dnsFilteringEnabled": dnsFilteringEnabled,
            "dnsFilteringRequested": dnsFilteringRequested,
            "dnsStartupFailure": dnsStartupFailure ?? "",
            "dnsUpstream": preferredUpstream?.label ?? "",
            "loadedIPv4Rules": originalNetworkIPv4.count, "loadedPortRules": originalNetworkPorts.count,
            "blockedIPv4Packets": stats["blockedIPv4Packets"] ?? 0,
            "blockedTCPPackets": stats["blockedTCPPackets"] ?? 0,
            "blockedUDPPackets": stats["blockedUDPPackets"] ?? 0,
            "blockedDNSQueries": stats["blockedDNSQueries"] ?? 0,
            "dohSuccessfulQueries": stats["dohSuccessfulQueries"] ?? 0,
            "dohFailedQueries": stats["dohFailedQueries"] ?? 0,
            "dnsReceivedQueries": stats["dnsReceivedQueries"] ?? 0,
            "dnsWrittenReplies": stats["dnsWrittenReplies"] ?? 0
        ]
        guard let payload = try? JSONSerialization.data(withJSONObject: reply),
              let response = makeUDPResponse(dns: payload, sourceAddress: udp.destinationAddress,
                destinationAddress: udp.sourceAddress, sourcePort: udp.destinationPort,
                destinationPort: udp.sourcePort, ipv6: false) else { return true }
        _ = packetFlow.writePackets([response], withProtocols: [NSNumber(value: family)])
        return true
    }

    private func matchesOriginalIPv4(_ packet: Data, family: Int32) -> Bool {
        return OriginalIPv4Policy.matches(packet, family: family, addresses: originalNetworkIPv4)
    }

    private func isSyntheticDNS(packet: Data, protocolNumber: Int32) -> Bool {
        guard let udp = parseUDP(packet: packet, protocolNumber: protocolNumber),
              udp.destinationPort == 53 else { return false }
        let target = udp.ipv6
            ? Data([0xfd, 0x00, 0xad, 0xad, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2])
            : Data([198, 18, 0, 2])
        return udp.destinationAddress == target
    }

    private func process(packet: Data, protocolNumber: Int32) async {
        guard !stopped else { return }
        // Synthetic DNS is handled here. Other traffic is sent to HEV by the single
        // PacketFlow reader when experimentalNativeEngine is enabled.
        if let udp = parseUDP(packet: packet, protocolNumber: protocolNumber),
           udp.destinationPort != 53, originalNetworkPorts.contains(udp.destinationPort) {
            return
        }
        guard let parsed = parseUDP(packet: packet, protocolNumber: protocolNumber),
              parsed.destinationAddress == Data(parsed.ipv6 ? [0xfd, 0x00, 0xad, 0xad, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2] : [198, 18, 0, 2]),
              parsed.destinationPort == 53,
              parsed.payload.count >= 12,
              parsed.payload[2] & 0xf8 == 0,
              let question = parseDNSQuestion(parsed.payload) else { return }

        recordRuleHit("dnsReceived")
        let dnsResponse: Data
        if isBlocked(question.name) {
            recordRuleHit("dns")
            dnsResponse = makeNXDomain(query: parsed.payload, questionEnd: question.endOffset)
        } else {
            do {
                let upstream = try await forwardDoH(parsed.payload)
                if !matches(question.name, in: allowedDomains), try containsBlockedAlias(upstream) {
                    recordRuleHit("cname")
                    dnsResponse = makeNXDomain(query: parsed.payload, questionEnd: question.endOffset)
                } else {
                    dnsResponse = upstream
                }
                recordRuleHit("dohSuccess")
            } catch {
                recordRuleHit("dohFailure")
                // Fail closed for DNS: return SERVFAIL rather than leak a plaintext query.
                dnsResponse = makeServerFailure(query: parsed.payload, questionEnd: question.endOffset)
            }
        }

        guard !stopped, let responsePacket = makeUDPResponse(
            dns: dnsResponse,
            sourceAddress: parsed.destinationAddress,
            destinationAddress: parsed.sourceAddress,
            sourcePort: parsed.destinationPort,
            destinationPort: parsed.sourcePort,
            ipv6: parsed.ipv6
        ) else { return }

        let written = packetFlow.writePackets([responsePacket], withProtocols: [NSNumber(value: protocolNumber)])
        recordRuleHit(written ? "dnsWritten" : "dnsWriteFailure")
    }

    // Inspect CNAME answers using the same original APK domain rules.
    private func containsBlockedAlias(_ dns: Data) throws -> Bool {
        guard let question = parseDNSQuestion(dns) else { throw URLError(.badServerResponse) }
        var offset = question.endOffset
        for _ in 0..<Int(read16(dns, 6)) {
            guard let owner = decodeDNSName(dns, at: offset),
                  owner.end + 10 <= dns.count else { throw URLError(.badServerResponse) }
            let type = read16(dns, owner.end)
            let length = Int(read16(dns, owner.end + 8))
            let start = owner.end + 10
            guard start + length <= dns.count else { throw URLError(.badServerResponse) }
            if type == 5 {
                guard let alias = decodeDNSName(dns, at: start), alias.end == start + length else {
                    throw URLError(.badServerResponse)
                }
                if isBlocked(alias.name) { return true }
            }
            offset = start + length
        }
        return false
    }

    private func decodeDNSName(_ dns: Data, at start: Int) -> (name: String, end: Int)? {
        var cursor = start
        var end: Int?
        var visited = Set<Int>()
        var labels = [String]()
        var expandedLength = 1
        while cursor < dns.count, visited.insert(cursor).inserted, visited.count <= 128 {
            let length = Int(dns[cursor])
            if length == 0 {
                return (labels.joined(separator: "."), end ?? cursor + 1)
            }
            if length & 0xc0 == 0xc0 {
                guard cursor + 1 < dns.count else { return nil }
                let pointer = ((length & 0x3f) << 8) | Int(dns[cursor + 1])
                guard pointer < cursor else { return nil }
                if end == nil { end = cursor + 2 }
                cursor = pointer
                continue
            }
            guard length < 64, cursor + 1 + length <= dns.count,
                  let label = String(data: dns.subdata(in: (cursor + 1)..<(cursor + 1 + length)), encoding: .ascii) else { return nil }
            expandedLength += length + 1
            guard expandedLength <= 255 else { return nil }
            labels.append(label)
            cursor += length + 1
        }
        return nil
    }

    private func isBlocked(_ hostname: String) -> Bool {
        var host = hostname.lowercased()
        if host.hasSuffix(".") { host.removeLast() }
        if matches(host, in: allowedDomains) { return false }
        return matches(host, in: blockedDomains)
    }

    private func matches(_ host: String, in domains: Set<String>) -> Bool {
        var candidate = host
        while !candidate.isEmpty {
            if domains.contains(candidate) { return true }
            guard let dot = candidate.firstIndex(of: ".") else { break }
            candidate = String(candidate[candidate.index(after: dot)...])
        }
        return false
    }

    private func forwardDoH(_ query: Data, remember: Bool = false) async throws -> Data {
        let endpoints: [EncryptedUpstream]
        if let preferredUpstream {
            endpoints = [preferredUpstream] + upstreams.filter { $0 != preferredUpstream }
        } else { endpoints = upstreams }
        var failures: [String] = []
        for endpoint in endpoints {
            guard !stopped else { throw URLError(.cancelled) }
            do {
                let data: Data
                switch endpoint {
                case .doh(let url): data = try await performDoH(query, endpoint: url)
                case .dot(let ip, let name): data = try await Self.performDoT(query, ip: ip, name: name)
                }
                try validateDNSResponse(data, query: query)
                let rcode = data[3] & 0x0f
                guard rcode != 2, rcode != 5 else { throw URLError(.dnsLookupFailed) }
                if remember {
                    guard rcode == 0, read16(data, 6) > 0 else { throw URLError(.dnsLookupFailed) }
                    preferredUpstream = endpoint
                }
                return data
            } catch {
                failures.append(endpoint.label + ": " + error.localizedDescription)
            }
        }
        throw NSError(domain: "AdGuardEncryptedDNS", code: 1,
                      userInfo: [NSLocalizedDescriptionKey: failures.joined(separator: "；")])
    }

    private func validateDNSResponse(_ data: Data, query: Data) throws {
        guard data.count >= 12, query.count >= 12,
              data[0] == query[0], data[1] == query[1],
              data[2] & 0x80 != 0,
              let requestQuestion = parseDNSQuestion(query),
              let responseQuestion = parseDNSQuestion(data),
              requestQuestion.name.lowercased() == responseQuestion.name.lowercased(),
              query.subdata(in: (requestQuestion.endOffset - 4)..<requestQuestion.endOffset) ==
                data.subdata(in: (responseQuestion.endOffset - 4)..<responseQuestion.endOffset) else {
            throw URLError(.badServerResponse)
        }
    }

    private func performDoH(_ query: Data, endpoint: URL) async throws -> Data {
        var request = URLRequest(url: endpoint)
        request.httpMethod = "POST"
        request.timeoutInterval = 3
        request.setValue("application/dns-message", forHTTPHeaderField: "Content-Type")
        request.setValue("application/dns-message", forHTTPHeaderField: "Accept")
        request.httpBody = query
        let (data, response) = try await dohSession.data(for: request)
        guard let http = response as? HTTPURLResponse,
              (200...299).contains(http.statusCode), http.url == endpoint,
              http.mimeType?.lowercased() == "application/dns-message" else {
            throw URLError(.badServerResponse)
        }
        return data
    }

    private static func performDoT(_ query: Data, ip: String, name: String) async throws -> Data {
        guard query.count >= 12, query.count <= 65535 else { throw URLError(.badURL) }
        return try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Data, Error>) in
            let queue = DispatchQueue(label: "adguard.dot")
            let tls = NWProtocolTLS.Options()
            let options = tls.securityProtocolOptions
            sec_protocol_options_set_tls_server_name(options, name)
            sec_protocol_options_set_min_tls_protocol_version(options, .TLSv12)
            sec_protocol_options_set_verify_block(options, { _, trust, complete in
                let certificateTrust = sec_trust_copy_ref(trust).takeRetainedValue()
                let policy = SecPolicyCreateSSL(true, name as CFString)
                guard SecTrustSetPolicies(certificateTrust, policy) == errSecSuccess else {
                    complete(false)
                    return
                }
                complete(SecTrustEvaluateWithError(certificateTrust, nil))
            }, queue)
            let connection = NWConnection(host: NWEndpoint.Host(ip), port: 853,
                                          using: NWParameters(tls: tls, tcp: NWProtocolTCP.Options()))
            var completed = false
            var sent = false
            func finish(_ result: Result<Data, Error>) {
                guard !completed else { return }
                completed = true
                connection.stateUpdateHandler = nil
                connection.cancel()
                continuation.resume(with: result)
            }
            var frame = Data([UInt8(query.count >> 8), UInt8(query.count & 255)])
            frame.append(query)
            connection.stateUpdateHandler = { state in
                guard !completed else { return }
                switch state {
                case .ready:
                    guard !sent else { return }
                    sent = true
                    connection.send(content: frame, completion: .contentProcessed { error in
                        if let error { finish(.failure(error)); return }
                        guard !completed else { return }
                        connection.receive(minimumIncompleteLength: 2, maximumLength: 2) { header, _, _, error in
                            if let error { finish(.failure(error)); return }
                            guard !completed, let header, header.count == 2 else {
                                finish(.failure(URLError(.badServerResponse))); return
                            }
                            let length = Int(header[header.startIndex]) * 256 + Int(header[header.startIndex + 1])
                            guard length >= 12 else { finish(.failure(URLError(.badServerResponse))); return }
                            connection.receive(minimumIncompleteLength: length, maximumLength: length) { body, _, _, error in
                                if let error { finish(.failure(error)); return }
                                guard let body, body.count == length else {
                                    finish(.failure(URLError(.badServerResponse))); return
                                }
                                finish(.success(Data(body)))
                            }
                        }
                    })
                case .failed(let error): finish(.failure(error))
                case .cancelled: finish(.failure(URLError(.cancelled)))
                default: break
                }
            }
            queue.asyncAfter(deadline: .now() + 3) { finish(.failure(URLError(.timedOut))) }
            connection.start(queue: queue)
        }
    }

    private struct ParsedUDP {
        let ipv6: Bool
        let sourceAddress: Data
        let destinationAddress: Data
        let sourcePort: UInt16
        let destinationPort: UInt16
        let payload: Data
    }

    private func parseUDP(packet: Data, protocolNumber: Int32) -> ParsedUDP? {
        if protocolNumber == AF_INET {
            guard packet.count >= 28, packet[0] >> 4 == 4 else { return nil }
            let ipHeaderLength = Int(packet[0] & 0x0f) * 4
            guard ipHeaderLength >= 20, packet.count >= ipHeaderLength + 8,
                  packet[9] == 17 else { return nil }
            let fragment = read16(packet, 6)
            guard fragment & 0x3fff == 0 else { return nil }
            let totalLength = Int(read16(packet, 2))
            guard totalLength >= ipHeaderLength + 8, totalLength <= packet.count else { return nil }
            let udpOffset = ipHeaderLength
            let udpLength = Int(read16(packet, udpOffset + 4))
            guard udpLength >= 8, udpOffset + udpLength <= totalLength else { return nil }
            return ParsedUDP(ipv6: false,
                             sourceAddress: packet.subdata(in: 12..<16),
                             destinationAddress: packet.subdata(in: 16..<20),
                             sourcePort: read16(packet, udpOffset),
                             destinationPort: read16(packet, udpOffset + 2),
                             payload: packet.subdata(in: (udpOffset + 8)..<(udpOffset + udpLength)))
        }

        if protocolNumber == AF_INET6 {
            guard packet.count >= 48, packet[0] >> 4 == 6, packet[6] == 17 else { return nil }
            let payloadLength = Int(read16(packet, 4))
            guard payloadLength >= 8, 40 + payloadLength <= packet.count else { return nil }
            let udpLength = Int(read16(packet, 44))
            guard udpLength >= 8, udpLength <= payloadLength else { return nil }
            return ParsedUDP(ipv6: true,
                             sourceAddress: packet.subdata(in: 8..<24),
                             destinationAddress: packet.subdata(in: 24..<40),
                             sourcePort: read16(packet, 40),
                             destinationPort: read16(packet, 42),
                             payload: packet.subdata(in: 48..<(40 + udpLength)))
        }
        return nil
    }

    private func parseDNSQuestion(_ dns: Data) -> (name: String, endOffset: Int)? {
        guard dns.count >= 17, read16(dns, 4) == 1 else { return nil }
        var offset = 12
        var labels = [String]()
        var terminated = false
        while offset < dns.count {
            let length = Int(dns[offset])
            offset += 1
            if length == 0 { terminated = true; break }
            // DNS question names in client queries should be uncompressed.
            guard length < 64, offset + length <= dns.count else { return nil }
            guard let label = String(data: dns.subdata(in: offset..<(offset + length)), encoding: .ascii) else { return nil }
            labels.append(label)
            offset += length
        }
        guard terminated, offset <= 267, offset + 4 <= dns.count else { return nil }
        return (labels.joined(separator: ".").lowercased(), offset + 4)
    }

    private func makeNXDomain(query: Data, questionEnd: Int) -> Data {
        makeErrorDNS(query: query, questionEnd: questionEnd, rcode: 3)
    }

    private func makeServerFailure(query: Data, questionEnd: Int) -> Data {
        makeErrorDNS(query: query, questionEnd: questionEnd, rcode: 2)
    }

    private func makeErrorDNS(query: Data, questionEnd: Int, rcode: UInt16) -> Data {
        guard query.count >= 12, questionEnd >= 12, questionEnd <= query.count else { return Data() }
        var response = Data(query.prefix(questionEnd))
        let originalFlags = read16(query, 2)
        let flags = UInt16(0x8000) | (originalFlags & 0x0100) | 0x0080 | rcode
        write16(flags, into: &response, at: 2)
        write16(1, into: &response, at: 4)
        write16(0, into: &response, at: 6)
        write16(0, into: &response, at: 8)
        write16(0, into: &response, at: 10)
        return response
    }

    private func makeUDPResponse(dns: Data, sourceAddress: Data, destinationAddress: Data,
                                 sourcePort: UInt16, destinationPort: UInt16,
                                 ipv6: Bool) -> Data? {
        guard !dns.isEmpty, sourceAddress.count == (ipv6 ? 16 : 4),
              destinationAddress.count == (ipv6 ? 16 : 4),
              dns.count + 8 <= 65507 else { return nil }
        let udpLength = dns.count + 8
        var udp = Data()
        append16(sourcePort, to: &udp)
        append16(destinationPort, to: &udp)
        append16(UInt16(udpLength), to: &udp)
        append16(0, to: &udp)
        udp.append(dns)

        var packet = Data()
        if ipv6 {
            packet.append(contentsOf: [0x60, 0, 0, 0])
            append16(UInt16(udpLength), to: &packet)
            packet.append(contentsOf: [17, 64])
            packet.append(sourceAddress)
            packet.append(destinationAddress)
            let checksum = transportChecksumIPv6(source: sourceAddress, destination: destinationAddress, payload: udp)
            write16(checksum == 0 ? 0xffff : checksum, into: &udp, at: 6)
            packet.removeAll(keepingCapacity: true)
            packet.append(contentsOf: [0x60, 0, 0, 0])
            append16(UInt16(udpLength), to: &packet)
            packet.append(contentsOf: [17, 64])
            packet.append(sourceAddress)
            packet.append(destinationAddress)
            packet.append(udp)
        } else {
            let totalLength = 20 + udpLength
            packet.append(contentsOf: [0x45, 0])
            append16(UInt16(totalLength), to: &packet)
            append16(0, to: &packet)
            append16(0x4000, to: &packet)
            packet.append(contentsOf: [64, 17])
            append16(0, to: &packet)
            packet.append(sourceAddress)
            packet.append(destinationAddress)
            let ipChecksum = internetChecksum(packet)
            write16(ipChecksum, into: &packet, at: 10)
            let checksum = transportChecksumIPv4(source: sourceAddress, destination: destinationAddress, payload: udp)
            write16(checksum == 0 ? 0xffff : checksum, into: &udp, at: 6)
            packet.append(udp)
        }
        return packet
    }

    private func transportChecksumIPv4(source: Data, destination: Data, payload: Data) -> UInt16 {
        var pseudo = Data()
        pseudo.append(source); pseudo.append(destination)
        pseudo.append(contentsOf: [0, 17])
        append16(UInt16(payload.count), to: &pseudo)
        pseudo.append(payload)
        return internetChecksum(pseudo)
    }

    private func transportChecksumIPv6(source: Data, destination: Data, payload: Data) -> UInt16 {
        var pseudo = Data()
        pseudo.append(source); pseudo.append(destination)
        append32(UInt32(payload.count), to: &pseudo)
        pseudo.append(contentsOf: [0, 0, 0, 17])
        pseudo.append(payload)
        return internetChecksum(pseudo)
    }

    private func internetChecksum(_ data: Data) -> UInt16 {
        var sum: UInt32 = 0
        var index = 0
        while index + 1 < data.count {
            sum += UInt32(read16(data, index))
            index += 2
        }
        if index < data.count { sum += UInt32(data[index]) << 8 }
        while (sum >> 16) != 0 { sum = (sum & 0xffff) + (sum >> 16) }
        return ~UInt16(sum & 0xffff)
    }

    private func read16(_ data: Data, _ offset: Int) -> UInt16 {
        (UInt16(data[offset]) << 8) | UInt16(data[offset + 1])
    }

    private func write16(_ value: UInt16, into data: inout Data, at offset: Int) {
        data[offset] = UInt8((value >> 8) & 0xff)
        data[offset + 1] = UInt8(value & 0xff)
    }

    private func append16(_ value: UInt16, to data: inout Data) {
        data.append(UInt8((value >> 8) & 0xff))
        data.append(UInt8(value & 0xff))
    }

    private func append32(_ value: UInt32, to data: inout Data) {
        data.append(UInt8((value >> 24) & 0xff))
        data.append(UInt8((value >> 16) & 0xff))
        data.append(UInt8((value >> 8) & 0xff))
        data.append(UInt8(value & 0xff))
    }
}
