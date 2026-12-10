import Foundation

final class RequestHandler: NSObject, NSExtensionRequestHandling {
    func beginRequest(with context: NSExtensionContext) {
        let shared = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: "group.com.example.adguardios")?.appendingPathComponent("rules.json")
        let data = shared.flatMap { try? Data(contentsOf: $0) }
            ?? (Bundle.main.url(forResource: "BlockerRules", withExtension: "json").flatMap { try? Data(contentsOf: $0) })
            ?? Data("[]".utf8)
        let item = NSExtensionItem()
        item.attachments = [NSItemProvider(item: data as NSData, typeIdentifier: "public.json")]
        context.completeRequest(returningItems: [item], completionHandler: nil)
    }
}