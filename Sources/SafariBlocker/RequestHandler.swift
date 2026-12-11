import Foundation

/// No-App-Group mode: the Safari extension reads only its bundled rule file.
/// This keeps the extension functional when the signing service cannot authorize
/// the shared application group entitlement.
final class RequestHandler: NSObject, NSExtensionRequestHandling {
    func beginRequest(with context: NSExtensionContext) {
        let data = Bundle.main.url(forResource: "BlockerRules", withExtension: "json")
            .flatMap { try? Data(contentsOf: $0) }
            ?? Data("[]".utf8)
        let item = NSExtensionItem()
        item.attachments = [NSItemProvider(item: data as NSData, typeIdentifier: "public.json")]
        context.completeRequest(returningItems: [item], completionHandler: nil)
    }
}