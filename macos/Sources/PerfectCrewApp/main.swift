import AppKit                 // macOS desktop UI framework (NSApplication, NSWindow, NSMenu, NSOpenPanel)
import Foundation             // Core utilities (Process, URL, FileManager, URLSession)
import UniformTypeIdentifiers // File type filters for NSOpenPanel (.png, .jpeg, .webP, .gif)
import WebKit                 // Embedded Safari engine (WKWebView) + JS<->Swift message bridge

private struct EmployeesResponse: Decodable, Sendable {
    let employees: [EmployeeStatus]
}

private struct EmployeeStatus: Decodable, Sendable, Equatable {
    let name: String
    let status: String
    let attentionNote: String?

    enum CodingKeys: String, CodingKey {
        case name, status
        case attentionNote = "attention_note"
    }

    var needsAttention: Bool {
        status == "attention" || status == "error"
    }
}

/// Main application controller for the native macOS shell.
///
/// Swift / AppKit concepts used here:
/// - `@MainActor`: guarantees all properties & methods run on the UI (main) thread,
///   which AppKit and WebKit require.
/// - `NSObject`: base class required by Objective-C protocols like `NSApplicationDelegate`.
/// - `NSApplicationDelegate`: receives app lifecycle callbacks (launch, quit, reopen).
/// - `NSWindowDelegate`: intercepts window close (`×` / Cmd+W) so it hides to the menu bar.
/// - `NSMenuDelegate`: refreshes the menu bar dropdown right before it opens.
/// - `WKNavigationDelegate` & `WKUIDelegate`: open external links (`target="_blank"` or off-localhost)
///   in the user's default macOS browser instead of navigating the embedded WebView away.
/// - `WKScriptMessageHandler`: receives `window.webkit.messageHandlers.perfectcrew.postMessage(...)`
///   calls sent from our Alpine.js frontend.
@MainActor
final class PerfectCrewDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, NSMenuDelegate, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
    // `!` means "implicitly unwrapped optional": nil at init, guaranteed non-nil once setup runs.
    private var window: NSWindow!
    private var webView: WKWebView!
    private var statusItem: NSStatusItem!
    private var statusMenu: NSMenu!
    // `?` means optional: holds the spawned `uv run perfectcrew` child process, or nil if external/stopped.
    private var backendProcess: Process?
    private var signalSources: [DispatchSourceSignal] = []
    private var statusPollTask: Task<Void, Never>?
    private var employees: [EmployeeStatus] = []
    private let port: Int
    private let projectRoot: URL

    /// Reads port and project root from environment variables (set by `justfile`),
    /// falling back to the current directory or its parent when run directly from `macos/`.
    override init() {
        let env = ProcessInfo.processInfo.environment
        self.port = Int(env["PERFECTCREW_PORT"] ?? "8765") ?? 8765

        if let rootEnv = env["PERFECTCREW_ROOT"], !rootEnv.isEmpty {
            self.projectRoot = URL(fileURLWithPath: rootEnv)
        } else {
            let cwd = URL(fileURLWithPath: FileManager.default.currentDirectoryPath)
            if FileManager.default.fileExists(atPath: cwd.appendingPathComponent("pyproject.toml").path) {
                self.projectRoot = cwd
            } else {
                // `swift run` inside `macos/` puts cwd in `macos/`, so step up one level to the repo root.
                self.projectRoot = cwd.deletingLastPathComponent()
            }
        }
        super.init()
    }

    /// Called by AppKit once the macOS app finishes starting.
    func applicationDidFinishLaunching(_ notification: Notification) {
        setupMainMenu()
        setupStatusItem()
        setupWindow()
        startBackendAndLoad()
        // Install signal handlers *after* spawning the child backend so `uv`/Python do not
        // inherit `SIG_IGN` across `exec` (which would cause `proc.terminate()` to be ignored).
        setupSignalHandlers()
        // Bring the app window to the front even when launched from a terminal (`just run`).
        NSApp.activate(ignoringOtherApps: true)
    }

    /// Routes terminal signals (`Ctrl+C`, `kill`, closed shell) through `NSApp.terminate(nil)`
    /// so `applicationWillTerminate` stops the child Python server instead of orphaning it.
    private func setupSignalHandlers() {
        for sig in [SIGINT, SIGTERM, SIGHUP] {
            signal(sig, SIG_IGN)
            let source = DispatchSource.makeSignalSource(signal: sig, queue: .main)
            source.setEventHandler {
                MainActor.assumeIsolated {
                    NSApp.terminate(nil)
                }
            }
            source.resume()
            signalSources.append(source)
        }
    }

    /// Called by AppKit right before the app exits; ensures the poller and child Python server stop cleanly.
    func applicationWillTerminate(_ notification: Notification) {
        signalSources.forEach { $0.cancel() }
        signalSources.removeAll()
        statusPollTask?.cancel()
        statusPollTask = nil
        stopBackend()
    }

    /// Keep the app alive in the menu bar when the main window is hidden/closed.
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        false
    }

    /// Re-open the main window if the app is reopened via Dock or Spotlight.
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag {
            showWindow()
        }
        return true
    }

    /// Intercept the window close button (`×`) so it hides to the menu bar instead of destroying the WebView.
    func windowShouldClose(_ sender: NSWindow) -> Bool {
        hideToMenuBar()
        return false
    }

    /// Builds a menu item targeting `self` (or a disabled info label when `action` is nil).
    private func makeMenuItem(
        _ title: String,
        action: Selector? = nil,
        keyEquivalent: String = "",
        modifiers: NSEvent.ModifierFlags? = nil
    ) -> NSMenuItem {
        let item = NSMenuItem(title: title, action: action, keyEquivalent: keyEquivalent)
        if action != nil {
            item.target = self
        } else {
            item.isEnabled = false
        }
        if let modifiers {
            item.keyEquivalentModifierMask = modifiers
        }
        return item
    }

    /// Builds the macOS menu bar programmatically (since we have no Xcode storyboard/nib).
    private func setupMainMenu() {
        let mainMenu = NSMenu()

        // First menu item becomes the bold app menu ("PerfectCrewApp") on macOS.
        let appMenuItem = NSMenuItem()
        mainMenu.addItem(appMenuItem)
        let appMenu = NSMenu()
        // `#selector(...)` references an `@objc`-exposed method invoked when the menu item or shortcut fires.
        appMenu.addItem(makeMenuItem("Reload", action: #selector(reloadWebView), keyEquivalent: "r"))
        appMenu.addItem(.separator())
        // Cmd+W and Cmd+Q both hide the window into the menu bar (and out of Cmd+Tab) so agents keep running.
        appMenu.addItem(makeMenuItem("Hide to Menu Bar", action: #selector(hideToMenuBar), keyEquivalent: "q"))
        appMenu.addItem(makeMenuItem("Close Window", action: #selector(hideToMenuBar), keyEquivalent: "w"))
        appMenu.addItem(.separator())
        // Cmd+Option+Q (or the menu bar dropdown's Quit item) actually terminates the app and backend.
        appMenu.addItem(
            makeMenuItem(
                "Quit Perfect Crew",
                action: #selector(quitApp),
                keyEquivalent: "q",
                modifiers: [.command, .option]
            )
        )
        appMenuItem.submenu = appMenu

        // Without an Edit menu wired to responder actions, Cmd+C / Cmd+V / Cmd+A don't work in WKWebView inputs.
        // Passing `target: nil` (the default) sends these actions to whichever control currently has focus.
        let editMenuItem = NSMenuItem()
        mainMenu.addItem(editMenuItem)
        let editMenu = NSMenu(title: "Edit")
        editMenu.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(withTitle: "Redo", action: Selector(("redo:")), keyEquivalent: "Z")
        editMenu.addItem(.separator())
        editMenu.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editMenuItem.submenu = editMenu

        NSApp.mainMenu = mainMenu
    }

    /// Creates the persistent macOS menu bar icon and attaches a live-updated dropdown menu.
    private func setupStatusItem() {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusMenu = NSMenu()
        statusMenu.delegate = self
        statusItem.menu = statusMenu
        updateStatusBarIcon()
    }

    /// Updates the menu bar icon and tooltip based on whether any employee currently needs attention.
    private func updateStatusBarIcon() {
        guard let button = statusItem.button else { return }
        let attentionList = employees.filter(\.needsAttention)

        if !attentionList.isEmpty {
            let symbol = NSImage(
                systemSymbolName: "bell.badge.fill",
                accessibilityDescription: "Perfect Crew — Attention Needed"
            )
            let config = NSImage.SymbolConfiguration(hierarchicalColor: .systemOrange)
            let colored = symbol?.withSymbolConfiguration(config)
            colored?.isTemplate = false
            button.image = colored
            let names = attentionList.map(\.name).joined(separator: ", ")
            button.toolTip = "Perfect Crew — Needs attention: \(names)"
        } else {
            let symbol = NSImage(
                systemSymbolName: "person.2.fill",
                accessibilityDescription: "Perfect Crew"
            )
            // Template images automatically match macOS light/dark menu bar appearances.
            symbol?.isTemplate = true
            button.image = symbol
            let workingCount = employees.filter { $0.status == "working" }.count
            if workingCount > 0 {
                button.toolTip = "Perfect Crew — \(workingCount) working"
            } else {
                button.toolTip = "Perfect Crew"
            }
        }
    }

    /// Rebuilds the menu bar dropdown right before macOS displays it so status is always current.
    func menuWillOpen(_ menu: NSMenu) {
        menu.removeAllItems()

        if window.isVisible {
            menu.addItem(makeMenuItem("Show Perfect Crew", action: #selector(showWindow)))
            menu.addItem(makeMenuItem("Hide to Menu Bar", action: #selector(hideToMenuBar)))
        } else {
            menu.addItem(makeMenuItem("Open Perfect Crew", action: #selector(showWindow)))
        }

        menu.addItem(.separator())

        let attentionList = employees.filter(\.needsAttention)
        if !attentionList.isEmpty {
            menu.addItem(makeMenuItem("Needs Attention (\(attentionList.count))"))
            for emp in attentionList {
                // Collapse internal newlines/spaces so multi-line attention notes stay a crisp single line.
                let singleLine = (emp.attentionNote ?? "")
                    .split(whereSeparator: \.isWhitespace)
                    .joined(separator: " ")
                let summary: String
                if emp.status == "error" && singleLine.isEmpty {
                    summary = "Error"
                } else if singleLine.count > 48 {
                    summary = "\(singleLine.prefix(47))…"
                } else {
                    summary = singleLine
                }
                let title = summary.isEmpty ? emp.name : "\(emp.name) — \(summary)"
                menu.addItem(makeMenuItem(title, action: #selector(showWindow)))
            }
        } else if !employees.isEmpty {
            let workingCount = employees.filter { $0.status == "working" }.count
            let statusText: String
            if workingCount > 0 {
                statusText = "\(workingCount) of \(employees.count) working…"
            } else {
                let noun = employees.count == 1 ? "employee" : "employees"
                statusText = "\(employees.count) \(noun) active"
            }
            menu.addItem(makeMenuItem(statusText))
        } else {
            menu.addItem(makeMenuItem("Running in background"))
        }

        menu.addItem(.separator())
        menu.addItem(makeMenuItem("Quit Perfect Crew", action: #selector(quitApp)))
    }

    /// Creates the native window and embedded `WKWebView`, wiring up the JS->Swift bridge.
    private func setupWindow() {
        // Exposes `window.webkit.messageHandlers.perfectcrew.postMessage(...)` inside JS.
        let contentController = WKUserContentController()
        contentController.add(self, name: "perfectcrew")

        let config = WKWebViewConfiguration()
        config.userContentController = contentController

        let rect = NSRect(x: 0, y: 0, width: 1120, height: 780)
        window = NSWindow(
            contentRect: rect,
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "Perfect Crew"
        window.minSize = NSSize(width: 820, height: 560)
        window.delegate = self
        window.center()

        webView = WKWebView(frame: rect, configuration: config)
        webView.navigationDelegate = self
        webView.uiDelegate = self
        // Show an immediate splash screen while the Python server boots in the background.
        webView.loadHTMLString(
            """
            <html><body style="font-family:-apple-system,sans-serif;background:#f8f7f4;color:#1b1a17;display:grid;place-items:center;height:100vh;margin:0">
              <div style="text-align:center">
                <h2 style="margin-bottom:6px">Starting Perfect Crew…</h2>
                <p style="color:#646056;margin:0">Launching local office engine</p>
              </div>
            </body></html>
            """,
            baseURL: nil
        )
        window.contentView = webView
        window.makeKeyAndOrderFront(nil)
    }

    /// Hides the window and removes the app from the Dock & Cmd+Tab switcher, leaving it running in the menu bar.
    @objc private func hideToMenuBar() {
        window.orderOut(nil)
        NSApp.setActivationPolicy(.accessory)
        if NSApp.isActive {
            NSApp.deactivate()
        }
    }

    /// Restores the app to the Dock & Cmd+Tab switcher and brings the main window to the front.
    @objc private func showWindow() {
        let wasAccessory = NSApp.activationPolicy() != .regular
        if wasAccessory {
            NSApp.setActivationPolicy(.regular)
        }
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        // Re-activate on the next runloop turn in case WindowServer finishes
        // transitioning `.accessory` -> `.regular` asynchronously.
        if wasAccessory {
            DispatchQueue.main.async { [weak self] in
                self?.window.makeKeyAndOrderFront(nil)
                NSApp.activate(ignoringOtherApps: true)
            }
        }
    }

    /// Truly quits the app (stopping the background Python backend in `applicationWillTerminate`).
    @objc private func quitApp() {
        NSApp.terminate(nil)
    }

    /// Reloads the current WebView page (wired to Cmd+R in `setupMainMenu`).
    /// `@objc` exposes this Swift method to AppKit's Objective-C selector dispatch.
    @objc private func reloadWebView() {
        webView.reload()
    }

    /// Launches the local Python server (unless `PERFECTCREW_EXTERNAL_SERVER=1`) and loads the UI once ready.
    private func startBackendAndLoad() {
        let env = ProcessInfo.processInfo.environment
        if env["PERFECTCREW_EXTERNAL_SERVER"] != "1" {
            launchPythonBackend()
        }
        waitForHealthAndOpen()
    }

    /// Spawns `uv run perfectcrew` as a child process bound to `127.0.0.1:<port>`.
    private func launchPythonBackend() {
        let proc = Process()
        proc.currentDirectoryURL = projectRoot

        // GUI apps on macOS often inherit a minimal PATH without Homebrew, so probe common `uv` locations first.
        let uvCandidates = ["/opt/homebrew/bin/uv", "/usr/local/bin/uv"]
        let uvPath = uvCandidates.first(where: { FileManager.default.isExecutableFile(atPath: $0) })
            ?? "/usr/bin/env"

        if uvPath == "/usr/bin/env" {
            proc.executableURL = URL(fileURLWithPath: "/usr/bin/env")
            proc.arguments = ["uv", "run", "perfectcrew", "--host", "127.0.0.1", "--port", "\(port)"]
        } else {
            proc.executableURL = URL(fileURLWithPath: uvPath)
            proc.arguments = ["run", "perfectcrew", "--host", "127.0.0.1", "--port", "\(port)"]
        }

        // Ensure tools invoked by AI employees (uv, Homebrew CLIs) are discoverable in PATH.
        var procEnv = ProcessInfo.processInfo.environment
        let extraPath = "/opt/homebrew/bin:/usr/local/bin:\(NSHomeDirectory())/.local/bin"
        procEnv["PATH"] = "\(extraPath):\(procEnv["PATH"] ?? "/usr/bin:/bin")"
        proc.environment = procEnv

        do {
            try proc.run()
            self.backendProcess = proc
        } catch {
            let alert = NSAlert()
            alert.messageText = "Could not start Perfect Crew backend"
            alert.informativeText = error.localizedDescription
            alert.runModal()
        }
    }

    /// Sends SIGTERM to the managed Python server process and waits briefly for it to release the port.
    private func stopBackend() {
        // `guard` exits early if there is no running process (Swift's preferred early-return pattern).
        guard let proc = backendProcess else { return }
        backendProcess = nil
        guard proc.isRunning else { return }
        proc.terminate()
        let deadline = Date().addingTimeInterval(3.0)
        while proc.isRunning && Date() < deadline {
            Thread.sleep(forTimeInterval: 0.05)
        }
    }

    /// Polls `/api/health` asynchronously (up to 15 seconds) and navigates the WebView once FastAPI is up.
    private func waitForHealthAndOpen() {
        let portNumber = self.port
        // `Task { ... }` starts an async coroutine; because this class is `@MainActor`,
        // awaiting network/sleep suspends without blocking the UI, then resumes safely on the main thread.
        Task {
            let healthURL = URL(string: "http://127.0.0.1:\(portNumber)/api/health")!
            let appURL = URL(string: "http://127.0.0.1:\(portNumber)/")!
            for _ in 0..<60 {
                // `try?` converts thrown errors (e.g. connection refused while booting) into `nil`.
                if let (_, resp) = try? await URLSession.shared.data(from: healthURL),
                   let http = resp as? HTTPURLResponse,
                   http.statusCode == 200
                {
                    webView.load(URLRequest(url: appURL))
                    startStatusPolling()
                    return
                }
                try? await Task.sleep(nanoseconds: 250_000_000) // 250 ms
            }
            webView.loadHTMLString(
                """
                <html><body style="font-family:-apple-system,sans-serif;padding:40px;background:#f8f7f4;color:#1b1a17">
                  <h2>Failed to connect to local Perfect Crew server</h2>
                  <p>Check that <code>uv run perfectcrew</code> runs in <code>\(projectRoot.path)</code>.</p>
                </body></html>
                """,
                baseURL: nil
            )
        }
    }

    /// Polls `/api/employees` in the background so the menu bar icon updates even while the window is hidden.
    private func startStatusPolling() {
        statusPollTask?.cancel()
        let employeesURL = URL(string: "http://127.0.0.1:\(port)/api/employees")!
        statusPollTask = Task { [weak self] in
            while !Task.isCancelled {
                if let (data, resp) = try? await URLSession.shared.data(from: employeesURL),
                   let http = resp as? HTTPURLResponse,
                   http.statusCode == 200,
                   let decoded = try? JSONDecoder().decode(EmployeesResponse.self, from: data),
                   self?.employees != decoded.employees
                {
                    self?.employees = decoded.employees
                    self?.updateStatusBarIcon()
                }
                try? await Task.sleep(nanoseconds: 4_000_000_000) // 4 seconds
            }
        }
    }

    /// Returns true if `url` points outside our local Perfect Crew web server.
    private func isExternalWebURL(_ url: URL) -> Bool {
        guard let scheme = url.scheme?.lowercased(), scheme == "http" || scheme == "https" else {
            return false
        }
        let host = url.host?.lowercased()
        let isLocal = (host == "127.0.0.1" || host == "localhost") && url.port == port
        return !isLocal
    }

    /// Present a native file picker when `<input type="file">` is triggered inside `WKWebView`.
    func webView(
        _ webView: WKWebView,
        runOpenPanelWith parameters: WKOpenPanelParameters,
        initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping @MainActor ([URL]?) -> Void
    ) {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.png, .jpeg, .webP, .gif]
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.beginSheetModal(for: window) { response in
            completionHandler(response == .OK ? panel.urls : nil)
        }
    }

    /// Open `target="_blank"` links (such as Markdown links in Chat/Journal) in the default browser.
    func webView(
        _ webView: WKWebView,
        createWebViewWith configuration: WKWebViewConfiguration,
        for navigationAction: WKNavigationAction,
        windowFeatures: WKWindowFeatures
    ) -> WKWebView? {
        if let url = navigationAction.request.url, isExternalWebURL(url) {
            NSWorkspace.shared.open(url)
        }
        return nil
    }

    /// Intercept normal clicks on external links so they open in the default browser instead of replacing the app UI.
    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping @MainActor @Sendable (WKNavigationActionPolicy) -> Void
    ) {
        if navigationAction.navigationType == .linkActivated,
           let url = navigationAction.request.url,
           isExternalWebURL(url)
        {
            NSWorkspace.shared.open(url)
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }

    /// Receives messages sent from JS via `window.webkit.messageHandlers.perfectcrew.postMessage(payload)`.
    ///
    /// Currently supports:
    /// - `{ action: "pickFolder", requestId: "..." }`: opens a native macOS folder picker sheet
    ///   (`NSOpenPanel`) and invokes `window.__perfectCrewOnFolderPicked(requestId, selectedPath)` in JS.
    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let body = message.body as? [String: Any],
              let action = body["action"] as? String
        else { return }

        if action == "pickFolder" {
            let requestId = body["requestId"] as? String ?? ""
            let panel = NSOpenPanel()
            panel.canChooseFiles = false
            panel.canChooseDirectories = true
            panel.allowsMultipleSelection = false
            panel.prompt = "Grant Folder"

            // Present the folder picker as a sheet attached to our window.
            // `[weak self]` avoids a retain cycle in the completion closure if the window closes mid-dialog.
            panel.beginSheetModal(for: window) { [weak self] response in
                let path = response == .OK ? (panel.url?.path ?? "") : ""
                // Escape backslashes and single quotes before interpolating into a JS string literal.
                let escapedId = requestId.replacingOccurrences(of: "\\", with: "\\\\")
                    .replacingOccurrences(of: "'", with: "\\'")
                let escapedPath = path.replacingOccurrences(of: "\\", with: "\\\\")
                    .replacingOccurrences(of: "'", with: "\\'")
                Task { @MainActor in
                    _ = try? await self?.webView.evaluateJavaScript(
                        "window.__perfectCrewOnFolderPicked('\(escapedId)', '\(escapedPath)');"
                    )
                }
            }
        }
    }
}

// MARK: - App Entry Point
// Top-level code in `main.swift` is the executable's entry point (like `if __name__ == "__main__":`).

let app = NSApplication.shared
// `.regular` gives the app a Dock icon, menu bar, and normal window focus (needed for CLI-launched Swift apps).
app.setActivationPolicy(.regular)
let delegate = PerfectCrewDelegate()
app.delegate = delegate
// Starts the infinite macOS UI event loop until the user quits.
app.run()
