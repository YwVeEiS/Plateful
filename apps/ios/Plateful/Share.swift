import Foundation

/// Files opened with Plateful ("Open in …", Files app): 3MF, STL, OBJ and ZIP are uploaded to the library with
/// the web view's sign-in, like apps/android/java/app/plateful/Share.java.
enum Share {
    struct Item {
        let file: URL
        let name: String
    }

    struct Failed: Error {
        let message: String
    }

    static let types = ["3mf", "stl", "obj", "zip"]

    /// Copy an opened file to the cache (files in Inbox or from other apps don't stay readable)
    static func copy(_ url: URL) throws -> Item {
        let name = String(url.lastPathComponent.replacingOccurrences(of: "\"", with: "").suffix(200))
        guard types.contains(url.pathExtension.lowercased()) else { throw Failed(message: Text.unsupported(name)) }
        let access = url.startAccessingSecurityScopedResource()
        defer { if access { url.stopAccessingSecurityScopedResource() } }
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("share", isDirectory: true)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let dest = dir.appendingPathComponent(UUID().uuidString + "." + url.pathExtension.lowercased())
        try FileManager.default.copyItem(at: url, to: dest)
        // "Open in" puts a copy into Documents/Inbox; it isn't needed any more
        if url.path.contains("/Documents/Inbox/") { try? FileManager.default.removeItem(at: url) }
        return Item(file: dest, name: name.isEmpty ? "model." + url.pathExtension : name)
    }

    /// Upload like the web app (POST api/files, ZIP to api/import/upload). Result: file id; 0 for a ZIP with
    /// several models (choosing only works in the web app).
    static func upload(base: URL, cookies: [HTTPCookie], agent: String, item: Item) async throws -> Int {
        let zip = item.name.lowercased().hasSuffix(".zip")
        let target = base.appendingPathComponent(zip ? "api/import/upload" : "api/files")
        let boundary = "----plateful" + UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        let head = "--\(boundary)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"\(item.name)\"\r\n"
            + "Content-Type: application/octet-stream\r\n\r\n"
        // the multipart body goes into a file, so large models don't have to fit into memory
        let body = item.file.appendingPathExtension("upload")
        FileManager.default.createFile(atPath: body.path, contents: Data(head.utf8))
        defer { try? FileManager.default.removeItem(at: body) }
        let out = try FileHandle(forWritingTo: body)
        out.seekToEndOfFile()
        let input = try FileHandle(forReadingFrom: item.file)
        while true {
            let chunk = input.readData(ofLength: 1 << 20)
            if chunk.isEmpty { break }
            out.write(chunk)
        }
        input.closeFile()
        out.write(Data("\r\n--\(boundary)--\r\n".utf8))
        out.closeFile()

        var req = URLRequest(url: target, timeoutInterval: 300)
        req.httpMethod = "POST"
        req.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        req.setValue("1", forHTTPHeaderField: "X-Plateful")
        req.setValue(agent, forHTTPHeaderField: "User-Agent")
        for (k, v) in HTTPCookie.requestHeaderFields(with: cookies.filter { matches($0, target) }) {
            req.setValue(v, forHTTPHeaderField: k)
        }
        let conf = URLSessionConfiguration.ephemeral
        conf.httpShouldSetCookies = false
        let (data, resp) = try await URLSession(configuration: conf).upload(for: req, fromFile: body)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        let json = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        if code == 401 { throw Failed(message: Text.signInFirst) }
        if code == 413 { throw Failed(message: Text.tooLarge(item.name)) }
        if code >= 400 || code == 0 {
            let detail = ((json?["detail"] as? [String: Any])?["code"] as? String) ?? ""
            if detail == "file_type" { throw Failed(message: Text.unsupported(item.name)) }
            throw Failed(message: Text.uploadFailed(item.name, "HTTP \(code)" + (detail.isEmpty ? "" : ", \(detail)")))
        }
        if zip {
            return ((json?["file"] as? [String: Any])?["id"] as? Int) ?? 0
        }
        guard let id = json?["id"] as? Int else { throw Failed(message: Text.unexpected(item.name)) }
        return id
    }

    private static func matches(_ c: HTTPCookie, _ url: URL) -> Bool {
        guard let host = url.host?.lowercased() else { return false }
        let domain = c.domain.lowercased()
        let hostOk = domain.hasPrefix(".") ? (host == domain.dropFirst() || host.hasSuffix(domain)) : host == domain
        return hostOk && url.path.hasPrefix(c.path) && (!c.isSecure || url.scheme == "https")
    }
}
