import SwiftUI

#if SNAPSHOTS
import AppKit

/// Development aid, compiled only with `SNAPSHOTS=1 build.sh`. Never part of a
/// normal build. Reads commands from `<H_UI_SNAPSHOT_DIR>/cmd` and writes PNGs
/// of the app's own window content into that folder, so screenshots need no
/// screen-recording permission.
///
///     shot NAME        window content
///     send TEXT        put TEXT in the composer and send it
///     history on|off  host on|off
///     connect          show the Connect sheet
///     stop | reconnect | close | reopen
///     wait SECONDS
@MainActor
final class SnapshotDriver {
    private let directory: URL
    private let model: AppModel
    private var window: NSWindow? {
        NSApp.windows.first { $0.isVisible && $0.styleMask.contains(.titled) && !($0 is NSPanel) }
    }
    private var queue: [String] = []
    private var busy = false
    private var timer: Timer?

    init(directory: URL, model: AppModel) {
        self.directory = directory
        self.model = model
        timer = Timer.scheduledTimer(withTimeInterval: 0.4, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.poll() }
        }
    }

    private func log(_ text: String) {
        let line = Data((text + "\n").utf8)
        let url = directory.appendingPathComponent("log")
        if let handle = try? FileHandle(forWritingTo: url) {
            handle.seekToEndOfFile()
            handle.write(line)
            try? handle.close()
        } else {
            try? line.write(to: url)
        }
    }

    private func poll() {
        let file = directory.appendingPathComponent("cmd")
        if let text = try? String(contentsOf: file, encoding: .utf8) {
            try? FileManager.default.removeItem(at: file)
            queue += text.split(separator: "\n").map(String.init)
        }
        guard !busy, !queue.isEmpty else { return }
        busy = true
        run(queue.removeFirst())
    }

    private func finish(after seconds: Double = 0.1) {
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds) { [self] in busy = false }
    }

    private func capture(_ name: String) {
        write(window, name)
        if let sheet = window?.attachedSheet { write(sheet, name + "-sheet") }
    }

    private func write(_ target: NSWindow?, _ name: String) {
        guard let target else { log("capture failed: no window"); return }
        // Own-window capture needs no screen-recording permission.
        typealias Capture = @convention(c) (CGRect, UInt32, UInt32, UInt32) -> Unmanaged<CGImage>?
        guard let symbol = dlsym(UnsafeMutableRawPointer(bitPattern: -2), "CGWindowListCreateImage") else {
            log("capture failed: CGWindowListCreateImage missing"); return
        }
        let create = unsafeBitCast(symbol, to: Capture.self)
        // kCGWindowListOptionIncludingWindow = 1 << 3, kCGWindowImageBoundsIgnoreFraming = 1 << 0
        guard let image = create(.null, 1 << 3, UInt32(target.windowNumber), 1 << 0)?.takeRetainedValue() else {
            log("capture failed: no image for window \(target.windowNumber)"); return
        }
        let rep = NSBitmapImageRep(cgImage: image)
        if let png = rep.representation(using: .png, properties: [:]) {
            try? png.write(to: directory.appendingPathComponent(name + ".png"))
            log("wrote \(name).png \(image.width)x\(image.height)")
        }
    }

    private static func findScrollView(_ view: NSView) -> NSScrollView? {
        if let scroll = view as? NSScrollView, scroll.documentView.map({ $0.frame.height > scroll.frame.height }) == true { return scroll }
        for child in view.subviews { if let found = findScrollView(child) { return found } }
        return nil
    }

    private func run(_ line: String) {
        let parts = line.split(separator: " ", maxSplits: 1).map(String.init)
        let argument = parts.count > 1 ? parts[1] : ""
        switch parts.first ?? "" {
        case "shot":
            capture(argument)
            finish()
        case "send":
            model.draft = argument
            model.send()
            finish()
        case "history":
            model.showHistory = argument != "off"
            finish(after: 0.8)
        case "host":
            model.showHost = argument != "off"
            finish(after: 0.6)
        case "state":
            log("phase \(model.phase) entries \(model.chat.entries.count) hasOlder \(model.chat.hasOlder) history \(model.history.exchanges.count) failure \(model.history.failure ?? "-")")
            finish()
        case "scrollup":
            model.scrollAwayRequest += 1
            finish(after: 0.8)
        case "chat":
            model.openChat(with: argument)
            finish(after: 3)
        case "section":
            model.section = OfficeSection(rawValue: argument) ?? .chat
            finish(after: 2.5)
        case "thread":
            if let feed = model.officeFeed {
                let threads = MeshThreads.group(feed.messages)
                feed.selectedThread = Int(argument).flatMap { threads.indices.contains($0) ? threads[$0].id : nil }
            }
            finish(after: 2.5)
        case "steps":
            for entry in model.chat.entries.reversed() { if case .assistant(let turn) = entry { model.chat.toggleSteps(turn.turnID); break } }
            finish(after: 0.6)
        case "check":
            if let id = model.statusCheckTurn { model.check(id) }
            finish(after: 1.5)
        case "close":
            window?.close()
            finish(after: 0.8)
        case "reopen":
            // The same event a Dock click sends.
            NSWorkspace.shared.openApplication(at: Bundle.main.bundleURL, configuration: NSWorkspace.OpenConfiguration())
            finish(after: 1.5)
        case "stop":
            model.stop()
            finish(after: 0.6)
        case "reconnect":
            model.connect()
            finish(after: 0.6)
        case "connect":
            model.showConnect = true
            finish(after: 0.6)
        case "wait":
            finish(after: Double(argument) ?? 1)
        default:
            log("unknown command: \(line)")
            finish()
        }
    }
}

struct SnapshotAttachment: NSViewRepresentable {
    let model: AppModel

    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        guard context.coordinator.driver == nil else { return view }
        guard let path = ProcessInfo.processInfo.environment["H_UI_SNAPSHOT_DIR"] else { return view }
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) {
            context.coordinator.driver = SnapshotDriver(directory: URL(fileURLWithPath: path), model: model)
        }
        return view
    }

    func updateNSView(_ view: NSView, context: Context) {}
    func makeCoordinator() -> Coordinator { Coordinator() }

    final class Coordinator { var driver: SnapshotDriver? }
}
#else
/// Release builds attach nothing.
struct SnapshotAttachment: View {
    let model: AppModel
    var body: some View { EmptyView() }
}
#endif
