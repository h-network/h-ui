#if SNAPSHOTS
import AppKit
import WebKit

/// Development aid, compiled only with `SNAPSHOTS=1 build.sh`. Never part of a
/// normal build. Reads commands from `<dir>/cmd` and writes PNGs of the app's
/// own views into `<dir>`, so screenshots need no screen-recording permission.
///
///     shot NAME      window content (web page or native status page)
///     sheet NAME     the Connect sheet
///     js CODE        evaluate script in the page
///     wait SECONDS   pause before the next command
final class SnapshotHook {
    private let directory: URL
    private let window: NSWindow
    private let content: ContentView
    private var queue: [String] = []
    private var busy = false

    init(directory: URL, window: NSWindow, content: ContentView) {
        self.directory = directory
        self.window = window
        self.content = content
        Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak self] _ in self?.poll() }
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

    private func finish() { busy = false }

    private func write(_ image: NSImage?, _ name: String) {
        guard let image, let tiff = image.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff),
              let png = rep.representation(using: .png, properties: [:]) else { log("capture failed: \(name)"); return }
        try? png.write(to: directory.appendingPathComponent(name + ".png"))
        log("wrote \(name).png")
    }

    private func draw(_ view: NSView) -> NSImage? {
        guard let rep = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return nil }
        view.cacheDisplay(in: view.bounds, to: rep)
        let image = NSImage(size: view.bounds.size)
        image.addRepresentation(rep)
        return image
    }

    private func run(_ line: String) {
        let parts = line.split(separator: " ", maxSplits: 1).map(String.init)
        let argument = parts.count > 1 ? parts[1] : ""
        switch parts.first ?? "" {
        case "shot":
            if let web = content.webView, !web.isHidden {
                web.takeSnapshot(with: nil) { [self] image, _ in write(image, argument); finish() }
            } else {
                write(draw(content), argument)
                finish()
            }
        case "sheet":
            write(window.attachedSheet?.contentView.flatMap(draw), argument)
            finish()
        case "js":
            if let web = content.webView {
                web.evaluateJavaScript(argument) { [self] result, error in
                    log("js -> \(String(describing: result)) \(error.map { "error: \($0.localizedDescription)" } ?? "")")
                    finish()
                }
            } else {
                log("js: no page")
                finish()
            }
        case "wait":
            DispatchQueue.main.asyncAfter(deadline: .now() + (Double(argument) ?? 1)) { [self] in finish() }
        default:
            log("unknown command: \(line)")
            finish()
        }
    }
}
#endif
