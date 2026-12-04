import UIKit
import WebKit

/// The start page of the desktop app (server address; later also "Local on this device") under plateful://app/,
/// after that the web app from the server in the same WKWebView.
///
/// The start page's Tauri calls (local_start …) arrive through the message handler "plateful" (start/ios.js).
/// Only the built-in page gets an answer: pages from the server can post to the handler, but are turned away.
final class WebViewController: UIViewController, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    private var web: WKWebView!
    /** Opened files that are uploaded as soon as the web app is open */
    private var pending: [Share.Item] = []
    private var uploading = false
    /** Open requests that arrived before the view existed */
    private var early: [URL] = []
    private var downloads: [ObjectIdentifier: URL] = [:]

    private static var version: String {
        Bundle.main.object(forInfoDictionaryKey: "PlatefulVersion") as? String ?? "0"
    }

    private var agent: String { "Plateful-iOS/\(Self.version)" }

    override func loadView() {
        let conf = WKWebViewConfiguration()
        conf.setURLSchemeHandler(StartPages(), forURLScheme: StartPages.scheme)
        conf.userContentController.addScriptMessageHandler(Bridge(), contentWorld: .page, name: "plateful")
        // "Mobile/…" is WebKit's default; pages detect phones and tablets by it
        conf.applicationNameForUserAgent = "Mobile/15E148 \(agent)"
        conf.allowsInlineMediaPlayback = true
        conf.mediaTypesRequiringUserActionForPlayback = []
        conf.websiteDataStore = .default()
        web = WKWebView(frame: .zero, configuration: conf)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = true
        web.isOpaque = false
        web.backgroundColor = UIColor { $0.userInterfaceStyle == .dark ? .black
            : UIColor(red: 0xf5 / 255, green: 0xf5 / 255, blue: 0xf7 / 255, alpha: 1) }
        #if DEBUG
        web.isInspectable = true
        #endif
        view = web
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        let urls = early
        early = []
        if !urls.isEmpty { open(urls: urls) }
        if web.url == nil { load(startUrl()) }
    }

    // MARK: Opening links and files

    /// Start, slicer link (bambustudioopen://, prusaslicer://, orcaslicer://) or opened files
    func open(urls: [URL]) {
        guard isViewLoaded else {
            early += urls
            return
        }
        let files = urls.filter(\.isFileURL)
        if let link = urls.first(where: { !$0.isFileURL }) {
            load(startUrl(open: link.absoluteString))
        }
        if !files.isEmpty { receive(files) }
    }

    private func receive(_ urls: [URL]) {
        toast(Text.taking(urls.count))
        var got: [Share.Item] = []
        var errors: [String] = []
        for u in urls {
            do {
                got.append(try Share.copy(u))
            } catch let e as Share.Failed {
                errors.append(e.message)
            } catch {
                errors.append("\(u.lastPathComponent): \(error.localizedDescription)")
            }
        }
        if !errors.isEmpty { alert(errors.joined(separator: "\n")) }
        if got.isEmpty {
            if web.url == nil { load(startUrl()) }
            return
        }
        pending += got
        if appPage() != nil { uploadPending() }
        else if web.url == nil { load(startUrl()) } // the start page connects, then it goes on
    }

    /// Current page if it is the web app (server), otherwise nil
    private func appPage() -> URL? {
        guard let cur = web.url, let s = cur.scheme, s == "http" || s == "https" else { return nil }
        return cur.path.hasPrefix("/api/") ? nil : cur
    }

    /// Address without #…
    private static func strip(_ url: URL) -> String {
        var c = URLComponents(url: url, resolvingAgainstBaseURL: false)!
        c.fragment = nil
        return c.string ?? url.absoluteString
    }

    /// Folder of the web app (without ?… and #…, with / at the end)
    private static func base(_ url: URL) -> URL {
        var c = URLComponents(url: url, resolvingAgainstBaseURL: false)!
        c.fragment = nil
        c.query = nil
        if !c.path.hasSuffix("/") {
            c.path = (c.path as NSString).deletingLastPathComponent
            if !c.path.hasSuffix("/") { c.path += "/" }
        }
        return c.url!
    }

    private func uploadPending() {
        guard !uploading, !pending.isEmpty, let page = appPage() else { return }
        uploading = true
        let todo = pending
        pending = []
        let base = Self.base(page)
        let agent = self.agent
        web.configuration.websiteDataStore.httpCookieStore.getAllCookies { cookies in
            Task { @MainActor in
                var ids: [Int] = []
                var errors: [String] = []
                var zipMany = false
                for it in todo {
                    do {
                        let id = try await Share.upload(base: base, cookies: cookies, agent: agent, item: it)
                        if id > 0 { ids.append(id) } else { zipMany = true }
                    } catch let e as Share.Failed {
                        errors.append(e.message)
                    } catch {
                        errors.append(Text.uploadFailed(it.name, error.localizedDescription))
                    }
                    try? FileManager.default.removeItem(at: it.file)
                }
                self.uploading = false
                if zipMany { errors.append(Text.zipMany) }
                if !errors.isEmpty { self.alert(errors.joined(separator: "\n")) }
                guard let now = self.appPage(), !ids.isEmpty else { return }
                let to = Self.strip(now) + (ids.count == 1 ? "#/print/\(ids[0])" : "#/library")
                if let u = URL(string: to) { self.load(u) }
            }
        }
    }

    private func startUrl(open: String? = nil, query: String? = nil) -> URL {
        var c = URLComponents(string: StartPages.origin + "/index.html")!
        if let open { c.queryItems = [URLQueryItem(name: "open", value: open)] }
        if let query { c.query = query }
        return c.url!
    }

    private func load(_ url: URL) {
        web.load(URLRequest(url: url))
    }

    // MARK: Navigation

    private static let slicerSchemes: Set<String> = ["bambustudioopen", "prusaslicer", "orcaslicer"]

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let u = action.request.url, let scheme = u.scheme?.lowercased() else { return decisionHandler(.cancel) }
        if action.shouldPerformDownload { return decisionHandler(.download) }
        let main = action.targetFrame?.isMainFrame ?? true
        switch scheme {
        case StartPages.scheme:
            // back to the start page: show the server choice there, otherwise it forwards again right away
            if action.navigationType == .backForward, main, !(u.query ?? "").contains("change=1") {
                decisionHandler(.cancel)
                load(startUrl(query: "change=1"))
                return
            }
            decisionHandler(.allow)
        case "http", "https":
            // start page → server, switching back and pages of the same server stay in the app;
            // links the user taps to other sites (MakerWorld …) open in the browser
            let cur = webView.url
            if cur == nil || cur?.scheme == StartPages.scheme || !main || Self.sameOrigin(cur!, u)
                || action.navigationType != .linkActivated {
                decisionHandler(.allow)
            } else {
                decisionHandler(.cancel)
                external(u)
            }
        case "about", "blob", "data":
            decisionHandler(.allow)
        default:
            decisionHandler(.cancel)
            if Self.slicerSchemes.contains(scheme) {
                load(startUrl(open: u.absoluteString))
            } else if scheme != "plateful-app" { // plateful-app://makerworld-login: Android only for now
                external(u)
            }
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        let disposition = (response.response as? HTTPURLResponse)?.value(forHTTPHeaderField: "Content-Disposition") ?? ""
        if response.isForMainFrame && (!response.canShowMIMEType || disposition.lowercased().hasPrefix("attachment")) {
            decisionHandler(.download)
        } else {
            decisionHandler(.allow)
        }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        uploadPending()
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        webView.reload()
    }

    /// target=_blank and window.open: open in the browser
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let u = action.request.url {
            if let s = u.scheme?.lowercased(), s == "http" || s == "https" { external(u) }
            else if action.targetFrame == nil { webView.load(action.request) } // blob: downloads and similar
        }
        return nil
    }

    private static func sameOrigin(_ a: URL, _ b: URL) -> Bool {
        a.scheme == b.scheme && a.host == b.host && a.port == b.port
    }

    private func external(_ u: URL) {
        UIApplication.shared.open(u)
    }

    // MARK: Downloads (e.g. timelapses, G-code): saved to a temporary file, then the share sheet

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                  suggestedFilename: String) async -> URL? {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("downloads/\(UUID().uuidString)",
                                                                                isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let name = suggestedFilename.isEmpty ? "download" : suggestedFilename
        let dest = dir.appendingPathComponent(name)
        downloads[ObjectIdentifier(download)] = dest
        return dest
    }

    func downloadDidFinish(_ download: WKDownload) {
        guard let file = downloads.removeValue(forKey: ObjectIdentifier(download)) else { return }
        let share = UIActivityViewController(activityItems: [file], applicationActivities: nil)
        share.popoverPresentationController?.sourceView = view
        share.popoverPresentationController?.sourceRect = CGRect(x: view.bounds.midX, y: view.bounds.midY,
                                                                 width: 0, height: 0)
        share.popoverPresentationController?.permittedArrowDirections = []
        present(share, animated: true)
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        downloads.removeValue(forKey: ObjectIdentifier(download))
        alert("\(Text.downloadFailed): \(error.localizedDescription)")
    }

    // MARK: JavaScript dialogs (alert/confirm of the web app)

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let a = UIAlertController(title: nil, message: message, preferredStyle: .alert)
        a.addAction(UIAlertAction(title: Text.ok, style: .default) { _ in completionHandler() })
        present(a, animated: true)
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let a = UIAlertController(title: nil, message: message, preferredStyle: .alert)
        a.addAction(UIAlertAction(title: Text.de ? "Abbrechen" : "Cancel", style: .cancel) { _ in completionHandler(false) })
        a.addAction(UIAlertAction(title: Text.ok, style: .default) { _ in completionHandler(true) })
        present(a, animated: true)
    }

    // MARK: Messages

    private func alert(_ text: String) {
        let a = UIAlertController(title: nil, message: text, preferredStyle: .alert)
        a.addAction(UIAlertAction(title: Text.ok, style: .default))
        (presentedViewController ?? self).present(a, animated: true)
    }

    /// Short note at the bottom, like a toast on Android
    private func toast(_ text: String) {
        let label = PaddedLabel()
        label.text = text
        label.textColor = .white
        label.backgroundColor = UIColor(white: 0.15, alpha: 0.92)
        label.font = .preferredFont(forTextStyle: .subheadline)
        label.numberOfLines = 0
        label.textAlignment = .center
        label.layer.cornerRadius = 12
        label.clipsToBounds = true
        label.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(label)
        NSLayoutConstraint.activate([
            label.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            label.bottomAnchor.constraint(equalTo: view.safeAreaLayoutGuide.bottomAnchor, constant: -24),
            label.widthAnchor.constraint(lessThanOrEqualTo: view.widthAnchor, constant: -48),
        ])
        UIView.animate(withDuration: 0.3, delay: 2.5, options: []) { label.alpha = 0 } completion: { _ in
            label.removeFromSuperview()
        }
    }
}

private final class PaddedLabel: UILabel {
    override func drawText(in rect: CGRect) {
        super.drawText(in: rect.inset(by: UIEdgeInsets(top: 10, left: 16, bottom: 10, right: 16)))
    }

    override var intrinsicContentSize: CGSize {
        let s = super.intrinsicContentSize
        return CGSize(width: s.width + 32, height: s.height + 20)
    }
}

/// Calls of the start page (apps/tauri/src/connect.js through start/ios.js). Local mode (Orca and backend on the
/// device) comes later; until then the start page only offers the server.
private final class Bridge: NSObject, WKScriptMessageHandlerWithReply {
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping (Any?, String?) -> Void) {
        let origin = message.frameInfo.securityOrigin
        guard message.frameInfo.isMainFrame, origin.protocol == StartPages.scheme, origin.host == "app",
              let body = message.body as? [String: Any], let cmd = body["cmd"] as? String else {
            return replyHandler(nil, "not_allowed")
        }
        switch cmd {
        case "local_available":
            replyHandler(false, nil)
        case "orca_status":
            replyHandler(["installed": false, "can_download": false, "size": 0, "version": "",
                          "progress": NSNull()], nil)
        default:
            replyHandler(nil, "not_supported")
        }
    }
}
