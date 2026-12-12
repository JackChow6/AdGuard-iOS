import Foundation
import Network
import Darwin

let rules = try String(contentsOfFile: CommandLine.arguments[1], encoding: .utf8)
let policy = OriginalPortPolicy(ruleText: rules)
let listener = SOCKS5LocalListener(policy: policy)
let ready = DispatchSemaphore(value: 0)
var proxyPort: UInt16 = 0
listener.start { result in
    proxyPort = (try? result.get()) ?? 0
    ready.signal()
}
guard ready.wait(timeout: .now() + 10) == .success, proxyPort != 0 else { fatalError("Proxy startup failed") }
print("PROXY_PORT=\(proxyPort)")
fflush(stdout)
DispatchQueue.main.asyncAfter(deadline: .now() + 90) { exit(0) }
dispatchMain()
