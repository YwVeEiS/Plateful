import Foundation
import WebKit

/// Serves the start page from the app bundle (folder "start") under plateful://app/.
final class StartPages: NSObject, WKURLSchemeHandler {
    static let scheme = "plateful"
    static let origin = "plateful://app"

    private let root = Bundle.main.resourceURL!.appendingPathComponent("start", isDirectory: true)

    func webView(_ webView: WKWebView, start task: WKURLSchemeTask) {
        guard let url = task.request.url, url.host == "app" else {
            return fail(task, 404)
        }
        var path = url.path
        if path.isEmpty || path == "/" { path = "/index.html" }
        let file = root.appendingPathComponent(String(path.dropFirst())).standardizedFileURL
        guard !path.contains(".."), file.path.hasPrefix(root.standardizedFileURL.path),
              let data = try? Data(contentsOf: file) else {
            return fail(task, 404)
        }
        let type: String
        switch file.pathExtension.lowercased() {
        case "html": type = "text/html; charset=utf-8"
        case "js": type = "text/javascript; charset=utf-8"
        case "css": type = "text/css; charset=utf-8"
        case "png": type = "image/png"
        default: type = "application/octet-stream"
        }
        let resp = HTTPURLResponse(url: url, statusCode: 200, httpVersion: "HTTP/1.1",
                                   headerFields: ["Content-Type": type, "Cache-Control": "no-cache"])!
        task.didReceive(resp)
        task.didReceive(data)
        task.didFinish()
    }

    func webView(_ webView: WKWebView, stop task: WKURLSchemeTask) {}

    private func fail(_ task: WKURLSchemeTask, _ code: Int) {
        let resp = HTTPURLResponse(url: task.request.url ?? URL(string: Self.origin)!, statusCode: code,
                                   httpVersion: "HTTP/1.1", headerFields: ["Content-Type": "text/plain"])!
        task.didReceive(resp)
        task.didReceive(Data("Not Found".utf8))
        task.didFinish()
    }
}
