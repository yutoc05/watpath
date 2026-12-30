import CoreLocation
import XCTest

/// The walkthrough in the demo video and the README's clips, played by `tools/demo/record.py`
/// while the Simulator records. It isn't a check of anything: it runs only when DEMO_DIR is set
/// (pass TEST_RUNNER_DEMO_DIR to xcodebuild), and it pauses so people can follow along. It writes
/// when its scenes start to scenes.json in DEMO_DIR, which the video and the clips are cut on.
final class DemoTour: XCTestCase {
    private var app: XCUIApplication!
    private var directory: URL!
    private var scenes: [[String: Any]] = []

    override func setUpWithError() throws {
        guard let path = ProcessInfo.processInfo.environment["DEMO_DIR"] else {
            throw XCTSkip("Only plays when recording the demo video")
        }
        directory = URL(fileURLWithPath: path)
        continueAfterFailure = false
    }

    /// One errand: find a room in E5, look around the building, then walk there from the SLC.
    @MainActor
    func testTour() throws {
        // Far away, so there's no blue dot, and directions ask where to start.
        XCUIDevice.shared.location = XCUILocation(location: CLLocation(latitude: 43.6426, longitude: -79.3871))
        app = XCUIApplication()
        app.launchArguments = ["-resetRecents", "-showTouches"]
        app.launch()
        XCTAssertTrue(app.buttons["Search"].waitForExistence(timeout: 10))
        pause(3)

        mark("street")
        slowDrag(from: CGVector(dx: 0.6, dy: 0.6), to: CGVector(dx: 0.45, dy: 0.68))
        pause(1)

        mark("search")
        app.buttons["Search"].tap()
        pause(1)
        type("e5 3101")
        pause(1.2)
        choose("Engineering 5")
        XCTAssertTrue(app.staticTexts["placeTitle"].waitForExistence(timeout: 5))
        mark("card")
        pause(2.2)
        dragCard(by: -420)
        pause(0.8)
        app.staticTexts["placeTitle"].coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5))
            .withOffset(CGVector(dx: 0, dy: 330))
            .press(forDuration: 0.05, thenDragTo: app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.12)), withVelocity: .slow, thenHoldForDuration: 0.2)
        mark("story")
        pause(3)
        app.buttons["Close"].tap()
        pause(1)

        mark("pathMap")
        mode("Path")
        pause(2)
        for floor in ["4", "5", "6", "3"] {
            tap("floor-\(floor)")
            pause(1.1)
        }
        app.pinch(withScale: 0.6, velocity: -0.6)
        pause(1.5)

        mark("directions")
        app.buttons["Search"].tap()
        pause(1)
        choose("Engineering 5")
        tap("directionsButton")
        pause(1)
        tap("originField")
        pause(0.8)
        type("slc")
        pause(0.8)
        choose("Student Life Centre")
        XCTAssertTrue(app.buttons["route-2"].waitForExistence(timeout: 5))
        mark("routes")
        pause(2.2)
        for index in [1, 2, 1] {
            app.buttons["route-\(index)"].tap()
            pause(1.8)
        }

        // Balanced: the bridge to MC and down its stairs, then outside to E5, which starts 37%
        // of the way along.
        mark("navigation")
        tap("start-1")
        let progress = app.descendants(matching: .any)["navigationProgress"]
        XCTAssertTrue(progress.waitForExistence(timeout: 5))
        pause(2)
        mark("walk")
        walk(from: 0.28, to: 0.64)
        pause(0.4)
        slowDrag(from: CGVector(dx: 0.82, dy: 0.42), to: CGVector(dx: 0.3, dy: 0.42))
        pause(1.6)
        for _ in 0..<20 where percent(progress) < 34 {
            walk(from: 0.26, to: 0.66)
            pause(0.2)
        }
        mark("outdoors")
        let arrived = app.staticTexts["You've arrived"]
        for _ in 0..<30 {
            if arrived.exists { break }
            walk(from: 0.26, to: 0.68)
            pause(0.2)
        }
        XCTAssertTrue(arrived.waitForExistence(timeout: 3))
        mark("arrived")
        pause(2.5)
        // Waiting for the app to settle can hold this tap for a while; the video cuts the wait.
        app.buttons["endNavigation"].tap()
        mark("done")
        pause(2.5)
        mark("end")
    }

    // MARK: - Steps

    @MainActor
    private func mode(_ name: String) {
        app.segmentedControls["mapModePicker"].buttons[name].tap()
    }

    /// How far along the route navigation is, from its progress bar.
    @MainActor
    private func percent(_ progress: XCUIElement) -> Int {
        Int((progress.value as? String ?? "").dropLast()) ?? 0
    }

    /// Pulls the card up by its title, or down.
    @MainActor
    private func dragCard(by points: CGFloat) {
        let title = app.staticTexts["placeTitle"].coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5))
        title.press(forDuration: 0.05, thenDragTo: title.withOffset(CGVector(dx: 0, dy: points)))
    }

    @MainActor
    private func type(_ text: String) {
        let field = app.textFields["searchText"]
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        for character in text {
            field.typeText(String(character))
            pause(0.15)
        }
    }

    @MainActor
    private func choose(_ name: String) {
        let result = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", name)).firstMatch
        XCTAssertTrue(result.waitForExistence(timeout: 5))
        result.tap()
    }

    @MainActor
    private func tap(_ identifier: String) {
        let button = app.buttons[identifier]
        XCTAssertTrue(button.waitForExistence(timeout: 5), "\(identifier) never appeared")
        button.tap()
    }

    @MainActor
    private func slowDrag(from: CGVector, to: CGVector) {
        app.coordinate(withNormalizedOffset: from)
            .press(forDuration: 0.15, thenDragTo: app.coordinate(withNormalizedOffset: to), withVelocity: .slow, thenHoldForDuration: 0.25)
    }

    /// A drag down the screen walks forward along the route.
    @MainActor
    private func walk(from: CGFloat, to: CGFloat) {
        slowDrag(from: CGVector(dx: 0.5, dy: from), to: CGVector(dx: 0.5, dy: to))
    }

    private func pause(_ seconds: Double) {
        Thread.sleep(forTimeInterval: seconds)
    }

    @MainActor
    private func mark(_ name: String) {
        scenes.append(["name": name, "time": Date().timeIntervalSince1970])
        let data = try? JSONSerialization.data(withJSONObject: scenes, options: [.prettyPrinted])
        try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        try? data?.write(to: directory.appendingPathComponent("scenes.json"))
    }
}
