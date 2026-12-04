import UIKit

/// Plateful for iOS and iPadOS: a WKWebView with the start page of the desktop app (apps/tauri/src) and after that
/// the web app from the server. See WebViewController.
@main
final class AppDelegate: UIResponder, UIApplicationDelegate {
    func application(_ application: UIApplication,
                     configurationForConnecting session: UISceneSession,
                     options: UIScene.ConnectionOptions) -> UISceneConfiguration {
        let config = UISceneConfiguration(name: nil, sessionRole: session.role)
        config.delegateClass = SceneDelegate.self
        return config
    }
}

final class SceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?
    private var web: WebViewController?

    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options: UIScene.ConnectionOptions) {
        guard let scene = scene as? UIWindowScene else { return }
        let web = WebViewController()
        let window = UIWindow(windowScene: scene)
        window.rootViewController = web
        window.makeKeyAndVisible()
        self.window = window
        self.web = web
        web.open(urls: options.urlContexts.map(\.url))
    }

    /// Slicer links (bambustudioopen://, prusaslicer://, orcaslicer://) and files opened with Plateful
    func scene(_ scene: UIScene, openURLContexts contexts: Set<UIOpenURLContext>) {
        web?.open(urls: contexts.map(\.url))
    }
}
