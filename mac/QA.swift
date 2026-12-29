// Compiled only into the disposable test target. All writes are restricted to
// the test folder, independent from the installed application's history.
import AppKit
import Foundation
import WebKit

enum CheckError: Error { case failed(String) }

@MainActor
func checkInterface(_ host: App) {
  guard !host.finished else { return }
  host.finished = true
  Task { @MainActor in
    let web = host.web!
    var observations: [String] = []
    func js(_ code: String) async throws -> String {
      let result = try await web.evaluateJavaScript(code)
      return String(describing: result ?? "")
    }
    func ready(_ selector: String) async throws {
      for _ in 0..<320 {
        let test =
          "!!(document.querySelector('#root[aria-busy=false]') && document.querySelector(\"\(selector)\"))"
        let x = try await js(test)
        if x == "1" || x == "true" { return }
        if try await js("document.querySelector('[role=alert]')?.textContent || ''") != "" { break }
        try await Task.sleep(nanoseconds: 150_000_000)
      }
      let body = try await js("document.body.innerText.slice(0,1200)")
      throw CheckError.failed("Expected \(selector). \(body)")
    }
    func click(_ selector: String, _ after: String) async throws {
      try await ready(selector)
      _ = try await js("document.querySelector(\"\(selector)\").click(); 'clicked'")
      try await ready(after)
      observations.append("\(selector) ⇒ \(after)")
    }
    @MainActor func snap(_ label: String, _ width: Int, _ height: Int) async throws {
      host.window.minSize = NSSize(width: 320, height: 360)
      host.window.setContentSize(NSSize(width: width, height: height))
      try await Task.sleep(nanoseconds: 350_000_000)
      let dims = try await js(
        "[innerWidth,document.documentElement.scrollWidth,innerHeight].join(',')")
      let values = dims.split(separator: ",").compactMap { Int($0) }
      guard values.count == 3, values[0] == width, values[1] <= width + 1 else {
        throw CheckError.failed("\(label) overflow \(dims)")
      }
      let cfg = WKSnapshotConfiguration()
      cfg.snapshotWidth = NSNumber(value: width)
      let image = try await web.takeSnapshot(configuration: cfg)
      guard let tiff = image.tiffRepresentation,
        let png = NSBitmapImageRep(data: tiff)?.representation(using: .png, properties: [:])
      else {
        throw CheckError.failed("No image")
      }
      try png.write(to: evidence.appendingPathComponent("\(label).png"))
      let screen = try await js("document.body.innerText")
      try screen.write(
        to: evidence.appendingPathComponent("\(label).txt"), atomically: true, encoding: .utf8)
      observations.append("\(label) at \(dims)")
    }
    do {
      try await ready("[data-act=answer]")
      try await snap("question", 1440, 900)
      try await snap("medium", 768, 940)
      try await snap("narrow", 390, 844)
      try await snap("desktop", 1280, 860)
      try await click("[data-act=answer][data-val='1']", "[data-act=reviewAll]")
      try await snap("fixed", 1280, 860)
      try await click("[data-act=answerBack]", "[data-act=answer]")
      try await click("[data-act=answer][data-val='0']", "[data-act=reviewAll]")
      try await snap("review", 1280, 860)
      try await click("[data-act=tab][data-val=kept]", ".review .field")
      try await snap("kept", 1280, 860)
      try await click("[data-act=tab][data-val=reason]", ".timeline")
      try await snap("evidence", 1280, 860)
      try await click("[data-act=reviewAll]", "dialog[open] [data-act=apply]")
      try await snap("approval", 1280, 860)
      try await click("[data-act=close]", "[data-act=reviewAll]")
      try await click("[data-act=reviewAll]", "dialog[open] [data-act=apply]")
      try await click("[data-act=apply]", "[data-act=reverse]")
      try await snap("receipt", 1280, 860)
      try await click("[data-act=reverse]", "[data-act=reviewAll]")
      try await snap("reverse", 1280, 860)
      try await click("[data-act=reviewAll]", "dialog[open] [data-act=apply]")
      try await click("[data-act=apply]", "[data-act=reverse]")
      try await click("[data-act=history]", "[data-act=moment]")
      try await snap("history", 1280, 860)
      try await click("[data-act=demo][data-val=dinner]", "[data-act=answer]")
      try await click("[data-act=search]", "#query")
      _ = try await js(
        "document.querySelector('#query').value='guest count birthday';document.querySelector('#searchForm').requestSubmit();'submitted'"
      )
      try await ready("[data-act=select]")
      try await snap("search", 1280, 860)
      try await click("[data-act=demo][data-val=moving]", "[data-act=reviewAll]")
      try await snap("moving", 1280, 860)
      try await click("[data-act=demo][data-val=seating]", "[data-act=answer]")
      try await snap("seating", 1280, 860)
      try await click("[data-act=demo][data-val=harbor]", "[data-act=answer]")
      try await snap("harbor", 1280, 860)
      try await click("[data-act=demo][data-val=roster]", "[data-act=partial]")
      try await snap("roster", 1280, 860)
      try await click("[data-act=partial]", "[data-act=reviewAll]")
      try await snap("partial", 1280, 860)
      try await click("[data-act=demo][data-val=passes]", "[data-act=skipIdentity]")
      try await snap("passes", 1280, 860)
      try await click("[data-act=demo][data-val=kits]", "[data-act=options]")
      try await click("[data-act=options]", "[data-act=calculateOptions]")
      try await click("[data-act=calculateOptions]", "[data-act=useOption]")
      try await snap("alternatives", 1280, 860)
      try await click("[data-act=useOption]", "[data-act=reviewAll]")
      try await snap("kits", 1280, 860)
      try await click("[data-act=demo][data-val=late]", "[data-act=deferHeld]")
      try await snap("late", 1280, 860)
      try await click("[data-act=deferHeld]", "[data-act=reviewAll]")
      try await snap("late-review", 1280, 860)
      try observations.joined(separator: "\n").write(
        to: evidence.appendingPathComponent("checks.txt"), atomically: true, encoding: .utf8)
      print("UNWIND interface checks passed.")
      exit(0)
    } catch {
      let message = String(describing: error)
      try? (observations.joined(separator: "\n") + "\n" + message).write(
        to: evidence.appendingPathComponent("failure.txt"), atomically: true, encoding: .utf8)
      print(message)
      exit(1)
    }
  }
}
