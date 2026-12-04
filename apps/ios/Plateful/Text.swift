import Foundation

/// The few messages of the app itself, German or English like the start page
enum Text {
    static let de = (Locale.preferredLanguages.first ?? "").lowercased().hasPrefix("de")

    static func taking(_ n: Int) -> String {
        de ? (n == 1 ? "Datei wird übernommen …" : "\(n) Dateien werden übernommen …")
            : (n == 1 ? "Adding the file …" : "Adding \(n) files …")
    }

    static func unsupported(_ name: String) -> String {
        de ? "Dateityp wird nicht unterstützt: \(name)" : "File type not supported: \(name)"
    }

    static let signInFirst = de ? "Bitte zuerst in Plateful anmelden und dann erneut teilen."
        : "Please sign in to Plateful first, then share again."
    static func tooLarge(_ name: String) -> String { de ? "Datei zu groß: \(name)" : "File too large: \(name)" }
    static func uploadFailed(_ name: String, _ detail: String) -> String {
        de ? "\(name): Hochladen fehlgeschlagen (\(detail))" : "\(name): upload failed (\(detail))"
    }
    static func unexpected(_ name: String) -> String {
        de ? "\(name): unerwartete Antwort" : "\(name): unexpected answer"
    }
    static let zipMany = de
        ? "Die ZIP enthält mehrere Modelle. Bitte in Plateful unter „Drucken“ öffnen und dort das Modell wählen."
        : "The ZIP contains several models. Please open it in Plateful under “Print” and choose the model there."
    static let downloadFailed = de ? "Download fehlgeschlagen" : "Download failed"
    static let ok = "OK"
}
