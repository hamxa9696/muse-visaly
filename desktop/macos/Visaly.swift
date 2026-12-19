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
                         WKUIDelegate, WKDownloadDelegate {
    private var window: NSWindow!
    private var webView: WKWebView!
    private var config: VisalyConfig?
    private var starting = false
    private var provenPort: Int?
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

    // Bit 80: visaly://open (the extension's "Open Visaly for me"
    // when the server is down). Waking always re-ensures the
    // server: the window may be open while the server died.
    func application(_ application: NSApplication,
                     open urls: [URL]) {
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        if !starting {
            if config == nil { config = VisalyConfig.load() }
            if config != nil { startAndLoad() }
        }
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
        restoreZoom()

        window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1280, height: 800),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered, defer: false)
        window.title = "Visaly"
        window.minSize = NSSize(width: 760, height: 500)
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

    // Zoom follows the standard browser steps and is remembered
    // between launches, like the window frame already is.
    private static let zoomSteps: [CGFloat] = [
        0.5, 0.67, 0.75, 0.8, 0.9, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0,
    ]
    private static let zoomKey = "VisalyPageZoom"

    private func setZoom(_ zoom: CGFloat) {
        webView.pageZoom = zoom
        UserDefaults.standard.set(Double(zoom), forKey: Self.zoomKey)
    }

    private func restoreZoom() {
        let saved = UserDefaults.standard.double(forKey: Self.zoomKey)
        if saved > 0 {
            webView.pageZoom = Self.zoomSteps.min(
                by: { abs($0 - CGFloat(saved)) < abs($1 - CGFloat(saved)) }
            ) ?? 1.0
        }
    }

    @objc private func actualSize(_ sender: Any?) {
        setZoom(1.0)
    }

    @objc private func zoomIn(_ sender: Any?) {
        let next = Self.zoomSteps.first { $0 > webView.pageZoom + 0.001 }
        setZoom(next ?? Self.zoomSteps.last!)
    }

    @objc private func zoomOut(_ sender: Any?) {
        let next = Self.zoomSteps.last { $0 < webView.pageZoom - 0.001 }
        setZoom(next ?? Self.zoomSteps.first!)
    }

    // MARK: - Server start, then load

    private func startAndLoad() {
        guard let config = config, !starting else { return }
        starting = true
        loaded = false
        webView.loadHTMLString(Self.startingHTML, baseURL: nil)

        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let proven = AppDelegate.ensureServer(config: config)
            DispatchQueue.main.async {
                guard let self = self else { return }
                self.starting = false
                if let proven = proven {
                    self.provenPort = proven.port
                    // loaded is set in didFinish, not here: a page
                    // that fails to load must retry the whole start
                    // on Reload/reopen, not reload a dead page.
                    self.webView.load(URLRequest(url: proven))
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

    private static let startingHTML = """
        <html><head><meta charset="utf-8"><style>
        body{font-family:-apple-system,BlinkMacSystemFont,sans-serif;
        display:flex;align-items:center;justify-content:center;
        height:100vh;margin:0;color:#fff;
        background:linear-gradient(135deg,#06283a,#0b3b4a 60%,#0f766e)}
        .box{text-align:center}
        .mark{width:64px;height:64px;margin:0 auto 14px;border-radius:16px;
        background:linear-gradient(135deg,#047857,#0f766e,#1d4ed8);
        display:flex;align-items:center;justify-content:center;
        font-size:34px;font-weight:800}
        h1{font-size:22px;margin:0 0 6px}
        p{margin:0;color:#99f6e4}
        .spin{width:22px;height:22px;margin:18px auto 0;border-radius:50%;
        border:3px solid rgba(255,255,255,.35);border-top-color:#fff;
        animation:spin 0.9s linear infinite}
        @keyframes spin{to{transform:rotate(360deg)}}
        @media (prefers-reduced-motion: reduce){.spin{animation:none}}
        </style></head><body><div class="box">
        <div class="mark" aria-hidden="true">V</div>
        <h1>Visaly</h1><p role="status">Starting Visaly…</p>
        <div class="spin" aria-hidden="true"></div>
        </div></body></html>
        """

    /// Ask the official launcher to start the server if needed and
    /// prove it answers. It opens no browser window; this app is
    /// the window. Returns true only when the dashboard answers.
    private static func ensureServer(config: VisalyConfig) -> URL? {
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
        let outPipe = Pipe()
        process.standardOutput = outPipe
        process.standardError = FileHandle.nullDevice
        do {
            try process.run()
        } catch {
            return nil
        }
        // Bounded: a wedged launcher must not strand the starting
        // screen forever.
        let deadline = Date().addingTimeInterval(45)
        while process.isRunning {
            if Date() >= deadline {
                process.terminate()
                let killDeadline = Date().addingTimeInterval(3)
                while process.isRunning && Date() < killDeadline {
                    Thread.sleep(forTimeInterval: 0.05)
                }
                if process.isRunning {
                    kill(process.processIdentifier, SIGKILL)
                }
                return nil
            }
            Thread.sleep(forTimeInterval: 0.05)
        }
        guard process.terminationStatus == 0 else { return nil }
        // Proven URL printed by the launcher (may be a spare port
        // when 8765 was held): load exactly what answered.
        let data = outPipe.fileHandleForReading.readDataToEndOfFile()
        let line = String(data: data, encoding: .utf8)?
            .split(separator: "\n").last.map(String.init) ?? ""
        if let url = URL(string: line.trimmingCharacters(
                in: .whitespaces)), url.host == "127.0.0.1" {
            return url
        }
        return config.dashboardURL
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
        return (url.port ?? 80) == (provenPort ?? config.port)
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
            // shouldPerformDownload lives on WKNavigationAction
            // (macOS 11.3+), never on WKNavigationResponse: a local
            // download link (export, pack, PDF) becomes a real
            // WKDownload handled below, not a page navigation.
            decisionHandler(navigationAction.shouldPerformDownload
                            ? .download : .allow)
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
    // MARK: - Load proof and navigation failure

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        if let url = webView.url, isLocalDashboard(url) {
            loaded = true
        }
    }

    private func navigationFailed(_ error: Error) {
        let nsError = error as NSError
        if nsError.code == NSURLErrorCancelled {
            return  // a newer navigation replaced this one
        }
        if !loaded {
            showFailure("Visaly started, but its page did not load ("
                        + nsError.localizedDescription + "). Try "
                        + "again, or run install.sh in your Visaly "
                        + "folder again.")
            return
        }
        loaded = false
        let alert = NSAlert()
        alert.alertStyle = .warning
        alert.messageText = "Visaly's page did not load"
        alert.informativeText = nsError.localizedDescription
            + " Visaly itself is still on this computer."
        alert.addButton(withTitle: "Try Again")
        alert.addButton(withTitle: "Not Now")
        alert.beginSheetModal(for: window) { [weak self] response in
            if response == .alertFirstButtonReturn {
                self?.startAndLoad()
            }
        }
    }

    func webView(_ webView: WKWebView,
                 didFail navigation: WKNavigation!,
                 withError error: Error) {
        navigationFailed(error)
    }

    func webView(_ webView: WKWebView,
                 didFailProvisionalNavigation navigation: WKNavigation!,
                 withError error: Error) {
        navigationFailed(error)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        loaded = false
        startAndLoad()
    }

    // MARK: - File picker (CV / document uploads)

    func webView(_ webView: WKWebView,
                 runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.beginSheetModal(for: window) { response in
            completionHandler(response == .OK ? panel.urls : nil)
        }
    }

    // MARK: - JavaScript dialogs

    func webView(_ webView: WKWebView,
                 runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = "Visaly"
        alert.informativeText = message
        alert.addButton(withTitle: "OK")
        alert.beginSheetModal(for: window) { _ in completionHandler() }
    }

    func webView(_ webView: WKWebView,
                 runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = "Visaly"
        alert.informativeText = message
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        alert.beginSheetModal(for: window) { response in
            completionHandler(response == .alertFirstButtonReturn)
        }
    }

    func webView(_ webView: WKWebView,
                 runJavaScriptTextInputPanelWithPrompt prompt: String,
                 defaultText: String?,
                 initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping (String?) -> Void) {
        let alert = NSAlert()
        alert.messageText = "Visaly"
        alert.informativeText = prompt
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        let field = NSTextField(frame: NSRect(x: 0, y: 0,
                                              width: 300, height: 24))
        field.stringValue = defaultText ?? ""
        alert.accessoryView = field
        alert.beginSheetModal(for: window) { response in
            completionHandler(response == .alertFirstButtonReturn
                              ? field.stringValue : nil)
        }
    }

    // MARK: - Downloads (exports, packs, PDFs)

    func webView(_ webView: WKWebView,
                 decidePolicyFor navigationResponse: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy)
                     -> Void) {
        // Server-initiated downloads: an attachment disposition,
        // or a type the web view cannot show, becomes a download.
        // (WKNavigationResponse has no shouldPerformDownload; that
        // property is on the navigation action, handled above.)
        let disposition = (navigationResponse.response
            as? HTTPURLResponse)?
            .value(forHTTPHeaderField: "Content-Disposition") ?? ""
        if disposition.lowercased().contains("attachment")
            || !navigationResponse.canShowMIMEType {
            decisionHandler(.download)
        } else {
            decisionHandler(.allow)
        }
    }

    func webView(_ webView: WKWebView,
                 navigationAction: WKNavigationAction,
                 didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView,
                 navigationResponse: WKNavigationResponse,
                 didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(_ download: WKDownload,
                  decideDestinationUsing response: URLResponse,
                  suggestedFilename: String,
                  completionHandler: @escaping (URL?) -> Void) {
        let downloads = FileManager.default.urls(
            for: .downloadsDirectory, in: .userDomainMask).first
            ?? FileManager.default.homeDirectoryForCurrentUser
        var name = suggestedFilename.isEmpty
            ? "visaly-download" : suggestedFilename
        name = (name as NSString).lastPathComponent
        var destination = downloads.appendingPathComponent(name)
        let base = (name as NSString).deletingPathExtension
        let ext = (name as NSString).pathExtension
        var counter = 2
        while FileManager.default.fileExists(atPath: destination.path) {
            let unique = ext.isEmpty
                ? "\(base) \(counter)" : "\(base) \(counter).\(ext)"
            destination = downloads.appendingPathComponent(unique)
            counter += 1
        }
        completionHandler(destination)
    }

    func downloadDidFinish(_ download: WKDownload) {
        let alert = NSAlert()
        alert.messageText = "Download saved"
        alert.informativeText = "The file is in your Downloads folder."
        alert.addButton(withTitle: "Show in Finder")
        alert.addButton(withTitle: "OK")
        alert.beginSheetModal(for: window) { response in
            if response == .alertFirstButtonReturn,
               let downloads = FileManager.default.urls(
                   for: .downloadsDirectory,
                   in: .userDomainMask).first {
                NSWorkspace.shared.open(downloads)
            }
        }
    }

    func download(_ download: WKDownload,
                  didFailWithError error: Error,
                  resumeData: Data?) {
        let alert = NSAlert()
        alert.alertStyle = .warning
        alert.messageText = "Download did not finish"
        alert.informativeText = error.localizedDescription
        alert.addButton(withTitle: "OK")
        alert.beginSheetModal(for: window) { _ in }
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
