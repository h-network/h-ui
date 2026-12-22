import AppKit

final class AppDelegate: NSObject, NSApplicationDelegate {
    private let content = ContentView()
    private var window: NSWindow!
    private var session: WebSession?
    private var gateway: AppGateway?
    private var profile: BackendProfile?
    private var generation = 0
    #if SNAPSHOTS
    private var snapshots: SnapshotHook?
    #endif

    // MARK: Lifecycle

    func applicationDidFinishLaunching(_ notification: Notification) {
        installMenus()
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1100, height: 760),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "H-UI"
        window.minSize = NSSize(width: 480, height: 420)
        window.contentView = content
        window.center()
        window.setFrameAutosaveName("H-UI.main")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        #if SNAPSHOTS
        if let path = ProcessInfo.processInfo.environment["H_UI_SNAPSHOT_DIR"] {
            snapshots = SnapshotHook(directory: URL(fileURLWithPath: path), window: window, content: content)
        }
        #endif
        startup()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    /// Gives the gateway its shutdown budget so a pending run is cancelled.
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let gateway else { return .terminateNow }
        self.gateway = nil
        Task { @MainActor in
            await gateway.close()
            NSApp.reply(toApplicationShouldTerminate: true)
        }
        return .terminateLater
    }

    private func startup() {
        do {
            profile = try ProfileStore.load()
        } catch let problem as SetupError {
            profile = nil
            needSetup(message: problem.message)
            return
        } catch {
            profile = nil
        }
        if profile == nil { needSetup(message: nil) } else { connect() }
    }

    // MARK: Connection flow

    private func needSetup(message: String?) {
        invalidate()
        window.title = "H-UI"
        content.showStatus(.needsSetup, actions: [("Connect…", { [weak self] in self?.presentSheet(message: nil) })])
        presentSheet(message: message)
    }

    private func presentSheet(message: String?) {
        guard window.attachedSheet == nil else { return }
        ConnectSheet(prefillServer: profile?.server.absoluteString ?? "", message: message) { [weak self] server, token in
            guard let self else { return nil }
            do {
                let url = try ServerURL.parse(server)
                let secret = try ServerURL.validateToken(token)
                guard ProfileStore.save(server: url, token: secret) else {
                    return "The connection could not be saved to the Keychain."
                }
                self.profile = BackendProfile(server: url, token: secret, fromEnvironment: false)
                DispatchQueue.main.async { self.connect() }
                return nil
            } catch let problem as SetupError {
                return problem.message
            } catch {
                return "That input could not be used."
            }
        }.present(on: window)
    }

    /// Drops the webview and hands back the old gateway for shutdown.
    @discardableResult
    private func invalidate() -> AppGateway? {
        generation += 1
        content.detachWeb()
        session = nil
        defer { gateway = nil }
        return gateway
    }

    @objc private func connect() {
        guard let profile else { needSetup(message: nil); return }
        let old = invalidate()
        let current = generation
        let host = profile.server.host ?? ""
        window.title = "H-UI — \(host)"
        content.showStatus(.connecting(host: host), actions: [])

        Task { @MainActor [self] in
            await old?.close()
            guard current == generation else { return }
            do {
                let assets = try AppAssets.load(from: Bundle.main.resourceURL!.appendingPathComponent("web"))
                let backend = try HAgentBackend(server: profile.server, token: profile.token)
                let started = try await AppGateway.start(
                    backend: backend, stateDirectory: ProfileStore.stateDirectory(),
                    scope: [profile.server.absoluteString], assets: assets)
                guard current == generation else { await started.close(); return }
                gateway = started
                started.onSignedOut = { [weak self] in self?.reloadWithFreshLaunch() }
                let web = WebSession(gateway: started, openExternal: { NSWorkspace.shared.open($0) })
                web.onState = { [weak self] state in
                    guard let self, current == self.generation else { return }
                    self.apply(state)
                }
                session = web
                web.prepare { [weak self] ok in
                    guard let self, current == self.generation else { return }
                    guard ok, let view = web.webView else { self.apply(.failed); return }
                    self.content.attach(view)
                    web.load(AppOrigin.entryURL(launchToken: started.newLaunchToken()))
                }
            } catch {
                guard current == generation else { return }
                apply(ConnectionState.from(error))
            }
        }
    }

    /// The web app signed out: start a fresh page-load session.
    private func reloadWithFreshLaunch() {
        guard let gateway, let session else { return }
        session.load(AppOrigin.entryURL(launchToken: gateway.newLaunchToken()))
    }

    private func apply(_ state: ConnectionState) {
        switch state {
        case .connected:
            content.showWeb()
        case .connecting, .needsSetup:
            content.showStatus(state, actions: [])
        case .unauthorised:
            content.showStatus(state, actions: [("Edit Connection…", { [weak self] in self?.presentSheet(message: nil) }),
                                                ("Disconnect", { [weak self] in self?.confirmForget() })])
        case .unreachable, .untrustedCertificate, .incompatible, .failed:
            content.showStatus(state, actions: [("Retry", { [weak self] in self?.connect() }),
                                                ("Edit Connection…", { [weak self] in self?.presentSheet(message: nil) }),
                                                ("Disconnect", { [weak self] in self?.confirmForget() })])
        }
    }

    private func confirmForget() {
        let alert = NSAlert()
        alert.messageText = "Disconnect and forget this server?"
        alert.informativeText = "The address and token are removed from the Keychain. Nothing changes on the server."
        alert.addButton(withTitle: "Forget Server")
        alert.addButton(withTitle: "Cancel")
        alert.beginSheetModal(for: window) { [weak self] response in
            guard response == .alertFirstButtonReturn, let self else { return }
            ProfileStore.forget()
            self.profile = nil
            let old = self.invalidate()
            Task { @MainActor in
                await old?.close()
                self.needSetup(message: nil)
            }
        }
    }

    // MARK: Menu actions

    @objc private func editConnection() { presentSheet(message: nil) }

    @objc private func reload() {
        if let web = session?.webView, !web.isHidden { web.reload() } else { connect() }
    }

    @objc private func reconnect() { connect() }

    @objc private func forget() { confirmForget() }

    @objc private func showAbout() {
        let body = NSMutableAttributedString()
        let font = NSFont.systemFont(ofSize: 11)
        func add(_ text: String) {
            body.append(NSAttributedString(string: text, attributes: [.font: font, .foregroundColor: NSColor.labelColor]))
        }
        add("Native window for the H-Network web UI. It talks directly to your h-agent.\n\n")
        if let url = Bundle.main.resourceURL?.appendingPathComponent("NOTICE"),
           let notice = try? String(contentsOf: url, encoding: .utf8) {
            add(notice)
        } else {
            add("Licensed under the PolyForm Noncommercial License 1.0.0. See LICENSE.")
        }
        add("\nThe third-party register is under Help ▸ Third-Party Notices.")
        NSApp.orderFrontStandardAboutPanel(options: [.credits: body])
    }

    @objc private func showThirdParty() {
        if let url = Bundle.main.resourceURL?.appendingPathComponent("THIRD-PARTY.md") { NSWorkspace.shared.open(url) }
    }

    // MARK: Menus

    private func item(_ title: String, _ action: Selector?, _ key: String = "",
                      modifiers: NSEvent.ModifierFlags = .command, target: AnyObject? = nil) -> NSMenuItem {
        let entry = NSMenuItem(title: title, action: action, keyEquivalent: key)
        entry.keyEquivalentModifierMask = modifiers
        entry.target = target
        return entry
    }

    private func submenu(_ title: String, _ items: [NSMenuItem]) -> NSMenuItem {
        let holder = NSMenuItem(title: title, action: nil, keyEquivalent: "")
        let menu = NSMenu(title: title)
        items.forEach(menu.addItem)
        holder.submenu = menu
        return holder
    }

    private func installMenus() {
        let bar = NSMenu()
        bar.addItem(submenu("H-UI", [
            item("About H-UI", #selector(showAbout), target: self),
            .separator(),
            item("Hide H-UI", #selector(NSApplication.hide(_:)), "h"),
            item("Hide Others", #selector(NSApplication.hideOtherApplications(_:)), "h", modifiers: [.command, .option]),
            item("Show All", #selector(NSApplication.unhideAllApplications(_:))),
            .separator(),
            item("Quit H-UI", #selector(NSApplication.terminate(_:)), "q"),
        ]))
        bar.addItem(submenu("Server", [
            item("Edit Connection…", #selector(editConnection), "n", target: self),
            item("Reload", #selector(reload), "r", target: self),
            item("Reconnect", #selector(reconnect), "r", modifiers: [.command, .shift], target: self),
            .separator(),
            item("Disconnect and Forget Server…", #selector(forget), target: self),
        ]))
        bar.addItem(submenu("Edit", [
            item("Undo", Selector(("undo:")), "z"),
            item("Redo", Selector(("redo:")), "z", modifiers: [.command, .shift]),
            .separator(),
            item("Cut", #selector(NSText.cut(_:)), "x"),
            item("Copy", #selector(NSText.copy(_:)), "c"),
            item("Paste", #selector(NSText.paste(_:)), "v"),
            item("Select All", #selector(NSText.selectAll(_:)), "a"),
        ]))
        bar.addItem(submenu("View", [
            item("Enter Full Screen", #selector(NSWindow.toggleFullScreen(_:)), "f", modifiers: [.command, .control]),
        ]))
        bar.addItem(submenu("Window", [
            item("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"),
            item("Zoom", #selector(NSWindow.performZoom(_:))),
            item("Close", #selector(NSWindow.performClose(_:)), "w"),
        ]))
        bar.addItem(submenu("Help", [
            item("Third-Party Notices", #selector(showThirdParty), target: self),
        ]))
        NSApp.mainMenu = bar
    }
}
