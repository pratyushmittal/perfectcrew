import AppKit      // macOS desktop UI framework (NSApplication, NSWindow, NSMenu, NSOpenPanel)
import Foundation  // Core utilities (Process, URL, FileManager, URLSession)
import WebKit      // Embedded Safari engine (WKWebView) + JS<->Swift message bridge

/// Main application controller for the native macOS shell.
///
/// Swift / AppKit concepts used here:
/// - `@MainActor`: guarantees all properties & methods run on the UI (main) thread,
///   which AppKit and WebKit require.
/// - `NSObject`: base class required by Objective-C protocols like `NSApplicationDelegate`.
/// - `NSApplicationDelegate`: receives app lifecycle callbacks (launch, quit, window close).
/// - `WKScriptMessageHandler`: receives `window.webkit.messageHandlers.perfectcrew.postMessage(...)`
///   calls sent from our Alpine.js frontend.
@MainActor
final class PerfectCrewDelegate: NSObject, NSApplicationDelegate, WKScriptMessageHandler {
    // `!` means "implicitly unwrapped optional": nil at init, guaranteed non-nil once `setupWindow()` runs.
    private var window: NSWindow!
    private var webView: WKWebView!
    // `?` means optional: holds the spawned `uv run perfectcrew` child process, or nil if external/stopped.
    private var backendProcess: Process?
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
        setupWindow()
        startBackendAndLoad()
        // Bring the app window to the front even when launched from a terminal (`just run`).
        NSApp.activate(ignoringOtherApps: true)
    }

    /// Called by AppKit right before the app exits; ensures the child Python server is stopped.
    func applicationWillTerminate(_ notification: Notification) {
        stopBackend()
    }

    /// Quit the app (and trigger `applicationWillTerminate`) when the user closes the window.
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        true
    }

    /// Builds the macOS menu bar programmatically (since we have no Xcode storyboard/nib).
    private func setupMainMenu() {
        let mainMenu = NSMenu()

        // First menu item becomes the bold app menu ("PerfectCrewApp") on macOS.
        let appMenuItem = NSMenuItem()
        mainMenu.addItem(appMenuItem)
        let appMenu = NSMenu()
        // `#selector(...)` references an `@objc`-exposed method invoked when the menu item or shortcut fires.
        appMenu.addItem(withTitle: "Reload", action: #selector(reloadWebView), keyEquivalent: "r")
        appMenu.addItem(.separator())
        appMenu.addItem(
            withTitle: "Quit Perfect Crew",
            action: #selector(NSApplication.terminate(_:)),
            keyEquivalent: "q"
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
        window.center()

        webView = WKWebView(frame: rect, configuration: config)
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

    /// Sends SIGTERM to the managed Python server process if it is still running.
    private func stopBackend() {
        // `guard` exits early if there is no running process (Swift's preferred early-return pattern).
        guard let proc = backendProcess, proc.isRunning else { return }
        proc.terminate()
        backendProcess = nil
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
