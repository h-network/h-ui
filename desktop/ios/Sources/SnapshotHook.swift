import SwiftUI

#if SNAPSHOTS
/// Development aid, compiled only with `SNAPSHOTS=1 build.sh`. Reads commands
/// from `<H_UI_SNAPSHOT_DIR>/cmd` and acts on the model; screenshots come from
/// `xcrun simctl io booted screenshot`.
///
///     send TEXT | history on|off | status on|off | host on|off | connect | stop | state | wait N
@MainActor
final class SnapshotDriver {
    static var shared: SnapshotDriver?

    private let directory: URL
    private let model: AppModel
    private var queue: [String] = []
    private var busy = false
    private var timer: Timer?

    static func start(_ model: AppModel) {
        guard shared == nil, let path = ProcessInfo.processInfo.environment["H_UI_SNAPSHOT_DIR"] else { return }
        shared = SnapshotDriver(directory: URL(fileURLWithPath: path), model: model)
    }

    private init(directory: URL, model: AppModel) {
        self.directory = directory
        self.model = model
        timer = Timer.scheduledTimer(withTimeInterval: 0.4, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.poll() }
        }
    }

    private func log(_ text: String) {
        let url = directory.appendingPathComponent("log")
        let line = Data((text + "\n").utf8)
        if let handle = try? FileHandle(forWritingTo: url) {
            handle.seekToEndOfFile(); handle.write(line); try? handle.close()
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

    private func run(_ line: String) {
        let parts = line.split(separator: " ", maxSplits: 1).map(String.init)
        let argument = parts.count > 1 ? parts[1] : ""
        let on = argument != "off"
        switch parts.first ?? "" {
        case "send": model.draft = argument; model.send(); finish()
        case "history": model.showHistory = on; finish(after: 0.8)
        case "status": model.showStatus = on; finish(after: 0.8)
        case "host": model.showHost = on; finish(after: 0.8)
        case "connect": model.showConnect = on; finish(after: 0.8)
        case "scrollup": model.scrollAwayRequest += 1; finish(after: 0.8)
        case "chat":
            model.openChat(with: argument)
            finish(after: 3)
        case "thread":
            if let feed = model.officeFeed {
                let threads = MeshThreads.group(feed.messages)
                feed.selectedThread = Int(argument).flatMap { threads.indices.contains($0) ? threads[$0].id : nil }
            }
            finish(after: 2.5)
        case "section":
            model.section = OfficeSection(rawValue: argument) ?? .chat
            finish(after: 2.5)
        case "steps":
            for entry in model.chat.entries.reversed() { if case .assistant(let turn) = entry { model.chat.toggleSteps(turn.turnID); break } }
            finish(after: 0.6)
        case "stop": model.stop(); finish(after: 0.6)
        case "state":
            log("phase \(model.phase) entries \(model.chat.entries.count) hasOlder \(model.chat.hasOlder)")
            finish()
        case "wait": finish(after: Double(argument) ?? 1)
        default: log("unknown command: \(line)"); finish()
        }
    }
}
#endif
