import AppKit
import UniformTypeIdentifiers
import WebKit

typealias Record = [String: Any]
typealias Reply = (Any?, String?) -> Void
private let appBundle = Bundle.main
private let entry = appBundle.resourceURL!.appendingPathComponent("ui/index.html")
private let engine = appBundle.executableURL!.deletingLastPathComponent().appendingPathComponent(
  "unwind-core")
private let jobs = DispatchQueue(label: "unwind.local.storage", qos: .userInitiated)
#if QA
  let evidence: URL = {
    let dir = Bundle.main.bundleURL.deletingLastPathComponent().appendingPathComponent(
      "interface-" + UUID().uuidString, isDirectory: true)
    do {
      try FileManager.default.createDirectory(
        at: dir, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
    } catch {
      print("Could not create a new private QA folder.")
      exit(1)
    }
    return dir
  }()
  private let home = evidence.appendingPathComponent("workspaces", isDirectory: true)
#else
  private let home = FileManager.default.urls(
    for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent(
      "UNWIND", isDirectory: true
    ).appendingPathComponent("Workspaces", isDirectory: true)
#endif

func failure(_ reason: String) -> Record { ["ok": false, "error": reason] }
var canceled: Record { ["ok": true, "data": NSNull()] }

// One process per request. Neither side listens on a socket. Parse one response and
// close both file descriptors, including after a failed child or interrupted swap.
private func send(_ request: Record, _ completion: @escaping (Record) -> Void) {
  jobs.async {
    let answer: Record
    do {
      var payload = try JSONSerialization.data(withJSONObject: request)
      payload.append(10)
      let process = Process()
      let input = Pipe()
      let output = Pipe()
      process.executableURL = engine
      process.arguments = ["pipe", home.path]
      process.environment = ["PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"]
      process.standardInput = input
      process.standardOutput = output
      process.standardError = FileHandle.nullDevice
      try process.run()
      try input.fileHandleForWriting.write(contentsOf: payload)
      try input.fileHandleForWriting.close()
      let raw = try output.fileHandleForReading.readToEnd() ?? Data()
      try output.fileHandleForReading.close()
      process.waitUntilExit()
      guard process.terminationStatus == 0,
        let decoded = try JSONSerialization.jsonObject(with: raw) as? Record
      else {
        throw CocoaError(.fileReadCorruptFile)
      }
      answer = decoded
    } catch {
      answer = failure(
        "The local engine stopped. Reload history to check for a pending recovery before retrying.")
    }
    DispatchQueue.main.async { completion(answer) }
  }
}

private func folderPicker(_ message: String) -> String? {
  let p = NSOpenPanel()
  p.canChooseDirectories = true
  p.canChooseFiles = false
  p.allowsMultipleSelection = false
  p.canCreateDirectories = false
  p.resolvesAliases = false
  p.message = message
  return p.runModal() == .OK ? p.url?.path : nil
}
private func authorize(_ title: String, _ detail: String, _ action: String) -> Bool {
  let panel = NSAlert()
  panel.messageText = title
  panel.informativeText = detail
  panel.alertStyle = .warning
  panel.addButton(withTitle: "Cancel")
  let approve = panel.addButton(withTitle: action)
  approve.hasDestructiveAction = true
  return panel.runModal() == .alertSecondButtonReturn
}

@MainActor
private func askPassword(create: Bool) -> String? {
  let alert = NSAlert()
  alert.messageText = create ? "Protect this folder’s history" : "Unlock this folder’s history"
  alert.informativeText =
    create
    ? "Choose at least 12 characters. UNWIND cannot reset this password. Original documents and exported receipts remain readable."
    : "Your password stays in this app until you lock the folder, change folders or quit."
  alert.addButton(withTitle: create ? "Protect history" : "Unlock")
  alert.addButton(withTitle: "Cancel")
  let fields = NSStackView()
  fields.orientation = .vertical
  fields.spacing = 8
  fields.alignment = .leading
  let password = NSSecureTextField(frame: NSRect(x: 0, y: 0, width: 340, height: 28))
  password.placeholderString = "Password"
  password.setAccessibilityLabel("Password")
  let confirm = NSSecureTextField(frame: password.frame)
  confirm.placeholderString = "Repeat password"
  confirm.setAccessibilityLabel("Repeat password")
  for field in create ? [password, confirm] : [password] {
    fields.addArrangedSubview(field)
    field.widthAnchor.constraint(equalToConstant: 340).isActive = true
  }
  fields.frame = NSRect(origin: .zero, size: fields.fittingSize)
  alert.accessoryView = fields
  alert.window.initialFirstResponder = password
  while alert.runModal() == .alertFirstButtonReturn {
    let secret = password.stringValue
    if !secret.isEmpty && secret.unicodeScalars.count <= 2048
      && (!create
        || (secret.unicodeScalars.count >= 12
          && secret.utf8.elementsEqual(confirm.stringValue.utf8)))
    {
      password.stringValue = ""
      confirm.stringValue = ""
      return secret
    }
    alert.informativeText =
      "Use 12 to 2,048 characters and enter exactly the same password in both fields."
  }
  return nil
}

final class App: NSObject, NSApplicationDelegate, WKNavigationDelegate,
  WKScriptMessageHandlerWithReply
{
  var window: NSWindow!
  var web: WKWebView!
  private var unlocked: (id: String, secret: String)?
  var authorizing = false
  var finished = false
  func applicationDidFinishLaunching(_ notification: Notification) {
    let cfg = WKWebViewConfiguration()
    cfg.websiteDataStore = .nonPersistent()
    cfg.preferences.javaScriptCanOpenWindowsAutomatically = false
    cfg.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: "unwind")
    web = WKWebView(frame: NSRect(x: 0, y: 0, width: 1280, height: 840), configuration: cfg)
    web.navigationDelegate = self
    web.allowsMagnification = true
    web.allowsLinkPreview = false
    let styles: NSWindow.StyleMask = [.titled, .closable, .miniaturizable, .resizable]
    window = NSWindow(contentRect: web.bounds, styleMask: styles, backing: .buffered, defer: false)
    window.isReleasedWhenClosed = false
    window.title = "UNWIND"
    window.appearance = NSAppearance(named: .aqua)
    window.contentView = web
    window.minSize = NSSize(width: 720, height: 580)
    window.center()
    #if QA
      window.setFrameOrigin(NSPoint(x: -12000, y: 0))
      window.orderBack(nil)
    #else
      window.setFrameAutosaveName("UNWIND.Main")
      window.makeKeyAndOrderFront(nil)
      NSApplication.shared.activate(ignoringOtherApps: true)
    #endif
    web.loadFileURL(entry, allowingReadAccessTo: entry.deletingLastPathComponent())
  }
  func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
  func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
    if authorizing {
      NSSound.beep()
      return .terminateCancel
    }
    return .terminateNow
  }
  func webView(
    _ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
    decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
  ) {
    guard let url = action.request.url, url.isFileURL,
      url.standardizedFileURL == entry.standardizedFileURL,
      action.targetFrame?.isMainFrame == true
    else {
      decisionHandler(.cancel)
      return
    }
    decisionHandler(.allow)
  }
  func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
    #if QA
      checkInterface(self)
    #endif
  }
  func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { webView.reload() }
  func userContentController(
    _ userContentController: WKUserContentController, didReceive message: WKScriptMessage,
    replyHandler reply: @escaping Reply
  ) {
    guard message.frameInfo.isMainFrame, message.webView === web,
      message.frameInfo.request.url?.standardizedFileURL == entry.standardizedFileURL,
      var req = message.body as? Record, let cmd = req["cmd"] as? String, !authorizing
    else {
      reply(failure("Unavailable request. Reload the app."), nil)
      return
    }
    req.removeValue(forKey: "_vault")
    let current = req["workspace"] as? String
    if let active = unlocked, current == active.id { req["_vault"] = active.secret }
    let sendReply: (Record) -> Void = { [self] r in
      if let data = r["data"] as? Record, data["history"] != nil, let id = data["id"] as? String {
        if data["protected"] as? Bool == true, let secret = req["_vault"] as? String {
          unlocked = (id, secret)
        } else {
          unlocked = nil
        }
      }
      reply(r, nil)
    }
    switch cmd {
    case "lock":
      unlocked = nil
      req = ["cmd": "start"]
      send(req, sendReply)
    case "unlock":
      guard let secret = askPassword(create: false) else {
        sendReply(canceled)
        return
      }
      req["cmd"] = "state"
      req["_vault"] = secret
      send(req, sendReply)
    case "connect":
      #if QA
        sendReply(failure("QA is limited to examples."))
        return
      #else
        let protect = req["protect"] as? Bool == true
        let compare = req["compare"] as? Bool == true
        let copies = req["copies"] as? Int ?? 1
        let git = req["git"] as? Bool == true
        guard !compare || ((1...24).contains(copies) && !git) else {
          sendReply(failure("Choose one to 24 earlier folders or local Git history."))
          return
        }
        guard
          let path = folderPicker(
            "Choose today’s work folder. UNWIND will save local copies of supported documents directly inside it."
          )
        else {
          sendReply(canceled)
          return
        }
        req = ["cmd": "connect", "root": path, "protect": protect]
        if protect {
          guard let secret = askPassword(create: true) else {
            sendReply(canceled)
            return
          }
          req["_vault"] = secret
        }
        if git { req["git"] = 30 }
        if compare {
          var earlier: [String] = []
          for number in 1...copies {
            guard
              let older = folderPicker(
                "Earlier folder \(number) of \(copies). Start with the oldest. Only files with matching names will be read."
              )
            else {
              sendReply(canceled)
              return
            }
            earlier.append(older)
          }
          req["earlier"] = earlier
        }
        send(req, sendReply)
      #endif
    case "reveal", "storage":
      var check = req
      check["cmd"] = "location"
      send(check) { r in
        guard let data = r["data"] as? Record, let path = data["path"] as? String else {
          sendReply(r)
          return
        }
        let url = cmd == "storage" ? home : URL(fileURLWithPath: path, isDirectory: true)
        NSWorkspace.shared.activateFileViewerSelecting([url])
        sendReply(canceled)
      }
    case "saveSnapshot":
      guard let fields = req["fields"] as? [String], !fields.isEmpty else {
        sendReply(failure("Select one or more fields."))
        return
      }
      let save = NSSavePanel()
      save.nameFieldStringValue = "Selected fields.json"
      save.allowedContentTypes = [.json]
      save.message =
        "Save \(fields.count) selected fields as readable data for an assistant. Choose a new, private location outside the tracked folder. No data will be sent."
      guard save.runModal() == .OK, let url = save.url else {
        sendReply(canceled)
        return
      }
      req["cmd"] = "snapshot"
      req["destination"] = url.path
      send(req, sendReply)
    case "saveReceipt":
      req["cmd"] = "export"
      send(req) { r in
        guard let data = r["data"] as? Record else {
          sendReply(r)
          return
        }
        let save = NSSavePanel()
        save.nameFieldStringValue = "UNWIND evidence.json"
        save.allowedContentTypes = [.json]
        save.message =
          "This readable report contains private documents and can include earlier versions. Choose a new, private file outside the tracked folder."
        guard save.runModal() == .OK, let url = save.url else {
          sendReply(canceled)
          return
        }
        do {
          let bytes = try JSONSerialization.data(
            withJSONObject: data, options: [.prettyPrinted, .sortedKeys])
          try bytes.write(to: url, options: .withoutOverwriting)
          sendReply(["ok": true, "data": true])
        } catch { sendReply(failure("Unable to save. Choose a new file name.")) }
      }
    case "apply", "resolve":
      authorizing = true
      var check = req
      check["cmd"] = cmd == "apply" ? "preview" : "state"
      send(check) { [self] r in
        guard let data = r["data"] as? Record,
          let folder = data[cmd == "apply" ? "location" : "folder"] as? String
        else {
          authorizing = false
          sendReply(r)
          return
        }
        let title: String
        let detail: String
        let action: String
        if cmd == "apply" {
          guard let stamp = req["approval"] as? String, data["ready"] as? Bool == true,
            let writes = data["writes"] as? Record, !writes.isEmpty,
            data["approval"] as? String == stamp
          else {
            authorizing = false
            sendReply(failure("This preview is out of date. Check the files and review again."))
            return
          }
          title =
            "Apply this recovery to \(writes.count) local file\(writes.count == 1 ? "" : "s")?"
          let names =
            writes.keys.sorted().prefix(8).joined(separator: "\n")
            + (writes.count > 8 ? "\n…and \(writes.count-8) more" : "")
          detail =
            "\(folder)\n\n\(names)\n\nClose these documents first. A private receipt will record the previous versions. Nothing will be sent or canceled."
          action = "Apply recovery"
        } else {
          guard let pending = data["pending"] as? Record, let id = req["id"] as? String,
            pending["id"] as? String == id
          else {
            authorizing = false
            sendReply(failure("That recovery is no longer pending."))
            return
          }
          guard let key = req["action"] as? String, let choices = pending["choices"] as? Record,
            let selected = choices[key] as? Record, let approval = req["approval"] as? String,
            selected["approval"] as? String == approval,
            let changes = selected["changes"] as? [Record]
          else {
            authorizing = false
            sendReply(failure("The remaining edits changed. Check the new list."))
            return
          }
          action =
            [
              "finish": "Finish recovery", "reverse": "Reverse changes", "preserve": "Save copies",
              "accept": "Keep current files",
            ][key] ?? "Check recovery"
          title = "\(action) in this folder?"
          let paths = Set(changes.compactMap { $0["path"] as? String }).sorted()
          let information =
            key == "preserve"
            ? "Save the unexpected contents under separate names."
            : key == "accept"
              ? "Record the current files and stop the interrupted attempt."
              : "\(changes.count) remaining field changes. The state of every temporary file will also be checked."
          detail = "\(folder)\n\n\(information)\n\n" + paths.prefix(8).joined(separator: "\n")
        }
        #if QA
          let accepted = URL(fileURLWithPath: folder).standardizedFileURL.path.hasPrefix(
            home.standardizedFileURL.path + "/")
        #else
          let accepted = authorize(title, detail, action)
        #endif
        if accepted {
          send(req) { [self] result in
            authorizing = false
            sendReply(result)
          }
        } else {
          authorizing = false
          sendReply(canceled)
        }
      }
    case "start", "state", "find", "demo", "capture", "preview", "consider", "observation",
      "receipt", "history", "export":
      send(req, sendReply)
    default: sendReply(failure("Unknown command."))
    }
  }
}

func installMenus() {
  let main = NSMenu()
  func submenu(_ name: String) -> NSMenu {
    let item = NSMenuItem()
    main.addItem(item)
    let menu = NSMenu(title: name)
    item.submenu = menu
    return menu
  }
  let product = submenu("UNWIND")
  product.addItem(
    withTitle: "About UNWIND", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)),
    keyEquivalent: "")
  product.addItem(.separator())
  product.addItem(
    withTitle: "Hide UNWIND", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
  product.addItem(
    withTitle: "Quit UNWIND", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
  let edit = submenu("Edit")
  for (label, selector, key) in [
    ("Undo typing", "undo:", "z"), ("Redo typing", "redo:", "Z"), ("Cut", "cut:", "x"),
    ("Copy", "copy:", "c"), ("Paste", "paste:", "v"), ("Select All", "selectAll:", "a"),
  ] {
    edit.addItem(withTitle: label, action: Selector((selector)), keyEquivalent: key)
  }
  let window = submenu("Window")
  window.addItem(
    withTitle: "Minimize", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
  window.addItem(
    withTitle: "Close", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
  NSApp.mainMenu = main
}
umask(0o077)
let app = NSApplication.shared
let delegate = App()
app.delegate = delegate
#if QA
  app.setActivationPolicy(.accessory)
#else
  app.setActivationPolicy(.regular)
#endif
installMenus()
app.run()
