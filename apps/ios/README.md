# Plateful for iOS and iPadOS

A lean Swift shell around a WKWebView, built with `xcodebuild` only. It shows the start page of the desktop app
(`apps/tauri/src`) and then the web app from your Plateful server. A local mode like on Android (backend and
Snapmaker Orca on the device) is planned; until then the app needs a server.

```bash
PLATEFUL_APP_ID=io.github.yourname.plateful apps/ios/build.sh          # simulator build
PLATEFUL_APP_ID=io.github.yourname.plateful apps/ios/build.sh --sim    # … installed and started in the booted simulator
PLATEFUL_APP_ID=io.github.yourname.plateful PLATEFUL_TEAM=ABCDE12345 apps/ios/build.sh --device   # for iPhone/iPad
DEBUG=1 apps/ios/build.sh --sim                                         # web view inspectable with Safari
```

| Variable | Default | Meaning |
|---|---|---|
| `PLATEFUL_APP_ID` | `com.example.plateful` | Bundle ID, set your own |
| `PLATEFUL_TEAM` | – | Apple team ID, needed for `--device` (Xcode → Settings → Accounts) |
| `PLATEFUL_BUILD_NUMBER` | number of Git commits | `CFBundleVersion`, must grow with every TestFlight upload |
| `DEVELOPER_DIR` | `/Applications/Xcode.app/Contents/Developer` | Xcode, even if `xcode-select` points to the Command Line Tools |
| `DEBUG` | – | `1` = Debug build, web view inspectable (Safari → Develop) |

Requirements: Xcode 16 or newer with the iOS platform. For a device you need an Apple ID in Xcode. With a free
account the app runs for 7 days and then has to be installed again. With the Apple Developer Program it runs for a
year, and TestFlight works too. Install a device build with Xcode (Window → Devices and Simulators) or
`xcrun devicectl device install app --device <id> apps/ios/build/xcode/Release-iphoneos/Plateful.app`.

The Xcode project (`Plateful.xcodeproj`) is kept small on purpose. `build.sh` generates the start page and the app
icon into `build/` before every build, so open the project in Xcode only after running `build.sh` once.

## Structure

| File | Purpose |
|---|---|
| `Plateful/WebViewController.swift` | WKWebView: start page, navigation (other sites open in Safari), downloads via the share sheet, uploads of opened files, JavaScript dialogs, bridge for the start page |
| `Plateful/StartPages.swift` | serves the start page from the app bundle under `plateful://app/` |
| `Plateful/Share.swift` | files opened with Plateful (3MF, STL, OBJ, ZIP) are uploaded to the library with the web view's sign-in, like on Android |
| `Plateful/AppDelegate.swift` | app and scene, receives slicer links and files |
| `start/ios.js` | replaces the Tauri calls of the start page with messages to the app; the app answers only the built-in page |
| `Plateful/Info.plist` | slicer links (`bambustudioopen://`, `prusaslicer://`, `orcaslicer://`), file types, local network |

## Notes

- The server sees the app as origin `plateful://app` (`frontend/src/lib/nativeapp.js`). "Change server" in the web
  app only appears once the server runs a version that knows this origin.
- Servers without TLS (`http://192.168.…`) are allowed (`NSAllowsArbitraryLoads`). On first contact iOS asks for
  access to the local network.
- Not yet: local mode, the share extension for links ("Share → Plateful" from Safari or MakerWorld) and the
  MakerWorld sign-in inside the app (Android only for now).
