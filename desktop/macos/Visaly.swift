// Visaly.app — a lightweight native Mac window for the local Visaly
// dashboard. Built on the person's own Mac by install.sh (swiftc, no
// Xcode project, no Electron): Contents/MacOS/Visaly is this file
// compiled, Contents/Resources/visaly-config.json says where the
// Visaly folder, its Python and its port are.
//
// The window only ever shows the local dashboard
// (http://127.0.0.1:<port>). Every other link — job boards, employer
// sites, mailto: — opens in the person's own browser, never inside
// this window. Starting/checking the server is delegated to the
// official launcher (`python -m ja.desktop_launch
// --ensure-server-only`) so the server child, its log and the launch
// record are exactly the ones every other Visaly start uses.
// Quitting this app does not stop the server: form filling and other
// Visaly windows may still be using it.

import Cocoa
import WebKit

struct VisalyConfig: Decodable {
    let repo: String
    let python: String
    let port: Int
    let native: Bool?

    var dashboardURL: URL {
        URL(string: "http://127.0.0.1:\(port)")!
    }

    static func load() -> VisalyConfig? {
        guard let url = Bundle.main.url(forResource: "visaly-config",
                                        withExtension: "json"),
              let data = try? Data(contentsOf: url),
              let config = try? JSONDecoder().decode(VisalyConfig.self,
                                                     from: data),
              (1...65535).contains(config.port) else {
            return nil
        }
        return config
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate,
                         NSWindowDelegate, WKNavigationDelegate,
                         WKUIDelegate {
    private var window: NSWindow!
    private var webView: WKWebView!
    private var config: VisalyConfig?
    private var starting = false
    private var loaded = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        buildMenu()
        buildWindow()
        config = VisalyConfig.load()
        guard config != nil else {
            showFailure("Visaly.app does not know where Visaly is "
                        + "installed. Run install.sh in your Visaly "
                        + "folder again, then open Visaly.app.")
            return
        }
        startAndLoad()
    }

    func applicationShouldTerminateAfterLastWindowClosed(
        _ sender: NSApplication) -> Bool {
        // The app quits; the local server keeps running on purpose
        // (see the note at the top of this file).
        return true
    }

    func applicationShouldHandleReopen(_ sender: NSApplication,
                                       hasVisibleWindows flag: Bool)
        -> Bool {
        window.makeKeyAndOrderFront(nil)
        if !loaded && !starting {
            startAndLoad()
        }
        return true
    }

    // MARK: - Window and menu

    private func buildWindow() {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .default()
        webView = WKWebView(frame: .zero, configuration: configuration)
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.allowsBackForwardNavigationGestures = true

        window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1280, height: 800),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered, defer: false)
        window.title = "Visaly"
        window.minSize = NSSize(width: 900, height: 600)
        window.contentView = webView
        window.delegate = self
        window.setFrameAutosaveName("VisalyMainWindow")
        if !window.setFrameUsingName("VisalyMainWindow") {
            window.center()
        }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func buildMenu() {
        let mainMenu = NSMenu()

        let appItem = NSMenuItem()
        mainMenu.addItem(appItem)
        let appMenu = NSMenu(title: "Visaly")
        appMenu.addItem(withTitle: "About Visaly",
                        action: #selector(NSApplication
                            .orderFrontStandardAboutPanel(_:)),
                        keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Reload",
                        action: #selector(reloadPage(_:)),
                        keyEquivalent: "r")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Quit Visaly",
                        action: #selector(NSApplication.terminate(_:)),
                        keyEquivalent: "q")
        appItem.submenu = appMenu

        let editItem = NSMenuItem()
        mainMenu.addItem(editItem)
        let editMenu = NSMenu(title: "Edit")
        editMenu.addItem(withTitle: "Undo",
                         action: NSSelectorFromString("undo:"),
                         keyEquivalent: "z")
        editMenu.addItem(withTitle: "Redo",
                         action: NSSelectorFromString("redo:"),
                         keyEquivalent: "Z")
        editMenu.addItem(.separator())
        editMenu.addItem(withTitle: "Cut",
                         action: #selector(NSText.cut(_:)),
                         keyEquivalent: "x")
        editMenu.addItem(withTitle: "Copy",
                         action: #selector(NSText.copy(_:)),
                         keyEquivalent: "c")
        editMenu.addItem(withTitle: "Paste",
                         action: #selector(NSText.paste(_:)),
                         keyEquivalent: "v")
        editMenu.addItem(withTitle: "Select All",
                         action: #selector(NSText.selectAll(_:)),
                         keyEquivalent: "a")
        editItem.submenu = editMenu

        let viewItem = NSMenuItem()
        mainMenu.addItem(viewItem)
        let viewMenu = NSMenu(title: "View")
        viewMenu.addItem(withTitle: "Reload",
                         action: #selector(reloadPage(_:)),
                         keyEquivalent: "r")
        viewMenu.addItem(.separator())
        viewMenu.addItem(withTitle: "Actual Size",
                         action: #selector(actualSize(_:)),
                         keyEquivalent: "0")
        viewMenu.addItem(withTitle: "Zoom In",
                         action: #selector(zoomIn(_:)),
                         keyEquivalent: "+")
        viewMenu.addItem(withTitle: "Zoom Out",
                         action: #selector(zoomOut(_:)),
                         keyEquivalent: "-")
        viewItem.submenu = viewMenu

        let windowItem = NSMenuItem()
        mainMenu.addItem(windowItem)
        let windowMenu = NSMenu(title: "Window")
        windowMenu.addItem(withTitle: "Minimize",
                           action: #selector(NSWindow
                               .performMiniaturize(_:)),
                           keyEquivalent: "m")
        windowMenu.addItem(withTitle: "Zoom",
                           action: #selector(NSWindow.performZoom(_:)),
                           keyEquivalent: "")
        windowMenu.addItem(.separator())
        windowMenu.addItem(withTitle: "Bring All to Front",
                           action: #selector(NSApplication
                               .arrangeInFront(_:)),
                           keyEquivalent: "")
        windowItem.submenu = windowMenu
        NSApp.windowsMenu = windowMenu

        NSApp.mainMenu = mainMenu
    }

    @objc private func reloadPage(_ sender: Any?) {
        if loaded {
            webView.reload()
        } else if !starting {
            startAndLoad()
        }
    }

    @objc private func actualSize(_ sender: Any?) {
        webView.pageZoom = 1.0
    }

    @objc private func zoomIn(_ sender: Any?) {
        webView.pageZoom = min(webView.pageZoom + 0.1, 3.0)
    }

    @objc private func zoomOut(_ sender: Any?) {
        webView.pageZoom = max(webView.pageZoom - 0.1, 0.5)
    }

    // MARK: - Server start, then load

    private func startAndLoad() {
        guard let config = config, !starting else { return }
        starting = true
        loaded = false
        webView.loadHTMLString(
            "<html><body style=\"font-family:-apple-system;"
            + "display:flex;align-items:center;justify-content:center;"
            + "height:100vh;margin:0;color:#444\">"
            + "<p>Starting Visaly…</p></body></html>",
            baseURL: nil)

        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let ok = AppDelegate.ensureServer(config: config)
            DispatchQueue.main.async {
                guard let self = self else { return }
                self.starting = false
                if ok {
                    self.loaded = true
                    self.webView.load(
                        URLRequest(url: config.dashboardURL))
                } else {
                    self.showFailure(
                        "Visaly could not start. A report was saved "
                        + "as visaly-launcher.log in your Visaly data "
                        + "folder. Send that file for help, or run "
                        + "install.sh in your Visaly folder again.")
                }
            }
        }
    }

    /// Ask the official launcher to start the server if needed and
    /// prove it answers. It opens no browser window; this app is
    /// the window. Returns true only when the dashboard answers.
    private static func ensureServer(config: VisalyConfig) -> Bool {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: config.python)
        process.arguments = ["-m", "ja.desktop_launch",
                             "--ensure-server-only"]
        process.currentDirectoryURL =
            URL(fileURLWithPath: config.repo)
        var environment = ProcessInfo.processInfo.environment
        let src = (config.repo as NSString)
            .appendingPathComponent("src")
        if let existing = environment["PYTHONPATH"], !existing.isEmpty {
            environment["PYTHONPATH"] = src + ":" + existing
        } else {
            environment["PYTHONPATH"] = src
        }
        environment["PYTHONUTF8"] = "1"
        environment["VISALY_PORT"] = String(config.port)
        // This app is already the window: the launcher must never
        // open Visaly.app (or a browser) on top of it.
        environment["VISALY_NO_MAC_APP"] = "1"
        process.environment = environment
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        do {
            try process.run()
        } catch {
            return false
        }
        process.waitUntilExit()
        return process.terminationStatus == 0
    }

    private func showFailure(_ message: String) {
        let alert = NSAlert()
        alert.alertStyle = .critical
        alert.messageText = "Visaly could not start"
        alert.informativeText = message
        alert.addButton(withTitle: "Try Again")
        alert.addButton(withTitle: "Quit Visaly")
        if alert.runModal() == .alertFirstButtonReturn {
            if config == nil {
                config = VisalyConfig.load()
            }
            if config != nil {
                startAndLoad()
                return
            }
        }
        NSApp.terminate(nil)
    }

    // MARK: - Localhost-only navigation

    private func isLocalDashboard(_ url: URL) -> Bool {
        guard let config = config,
              url.scheme == "http",
              let host = url.host,
              host == "127.0.0.1" || host == "localhost" else {
            return false
        }
        return (url.port ?? 80) == config.port
    }

    func webView(_ webView: WKWebView,
                 decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy)
                     -> Void) {
        guard let url = navigationAction.request.url else {
            decisionHandler(.cancel)
            return
        }
        if url.absoluteString == "about:blank"
            || isLocalDashboard(url) {
            decisionHandler(.allow)
            return
        }
        // Anything else belongs in the person's own browser (or
        // mail app), never inside the Visaly window.
        if let scheme = url.scheme,
           ["http", "https", "mailto", "tel"].contains(scheme) {
            NSWorkspace.shared.open(url)
        }
        decisionHandler(.cancel)
    }

    func webView(_ webView: WKWebView,
                 createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction,
                 windowFeatures: WKWindowFeatures) -> WKWebView? {
        // target=_blank / window.open: local pages stay in this
        // window; everything else goes to the person's browser.
        if let url = navigationAction.request.url {
            if isLocalDashboard(url) {
                webView.load(URLRequest(url: url))
            } else if let scheme = url.scheme,
                      ["http", "https", "mailto", "tel"]
                        .contains(scheme) {
                NSWorkspace.shared.open(url)
            }
        }
        return nil
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
