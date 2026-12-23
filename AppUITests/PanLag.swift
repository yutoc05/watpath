import XCTest

/// Pans the Street Map back and forth while `tools/pan_lag/measure.py` records the screen,
/// to measure how far the campus trails Apple's map. It isn't a check: it runs only when
/// PAN_LAG is set (pass TEST_RUNNER_PAN_LAG to xcodebuild), to the number of frames our layer
/// should wait for Apple's, or to "default".
final class PanLag: XCTestCase {
    @MainActor
    func testPanning() throws {
        guard let delay = ProcessInfo.processInfo.environment["PAN_LAG"] else { throw XCTSkip("Only runs when measuring lag") }
        let app = XCUIApplication()
        app.launchArguments = ["-resetRecents"] + (Int(delay) == nil ? [] : ["-mapFrameDelay", delay])
        app.launch()
        XCTAssertTrue(app.buttons["Search"].waitForExistence(timeout: 10))
        sleep(4)  // the campus fades in, and Apple's tiles load
        let left = app.coordinate(withNormalizedOffset: CGVector(dx: 0.25, dy: 0.5))
        let right = app.coordinate(withNormalizedOffset: CGVector(dx: 0.75, dy: 0.5))
        for speed in [300.0, 300, 900, 900] {
            left.press(forDuration: 0.05, thenDragTo: right, withVelocity: XCUIGestureVelocity(speed), thenHoldForDuration: 0.2)
            right.press(forDuration: 0.05, thenDragTo: left, withVelocity: XCUIGestureVelocity(speed), thenHoldForDuration: 0.2)
        }
        // And let go mid-swipe, so the map glides.
        left.press(forDuration: 0.05, thenDragTo: right, withVelocity: .fast, thenHoldForDuration: 0)
        sleep(2)
        right.press(forDuration: 0.05, thenDragTo: left, withVelocity: .fast, thenHoldForDuration: 0)
        sleep(2)
    }
}
