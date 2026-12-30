import XCTest

/// End-to-end Street Map flows, driven through the real UI. Set
/// TEST_RUNNER_SCREENSHOT_DIR when running xcodebuild to also save screenshots.
final class StreetMapFlowTests: XCTestCase {
    private var app: XCUIApplication!

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    @MainActor
    private func launch(_ arguments: [String] = []) {
        app = XCUIApplication()
        app.launchArguments = ["-resetRecents"] + arguments
        app.launch()
        dismissLocationPromptIfShown()
    }

    @MainActor
    func testSearchingACodeOpensTheBuildingCard() {
        launch()
        search(for: "mc")
        tapResult(beginningWith: "Mathematics & Computer")
        XCTAssertEqual(cardTitle(), "Mathematics & Computer")
        XCTAssertTrue(app.staticTexts["Entrances (5)"].waitForExistence(timeout: 2))
        saveScreenshot("building-card")
    }

    @MainActor
    func testACardEndsWithStoriesAndWhereTheyreFrom() {
        launch()
        search(for: "dp")
        tapResult(beginningWith: "Dana Porter Library")
        XCTAssertTrue(app.staticTexts["Entrances (2)"].waitForExistence(timeout: 2))
        XCTAssertTrue(app.staticTexts["Exits only (1)"].exists, "a way out isn't a way in")
        let title = app.staticTexts["placeTitle"].coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5))
        title.press(forDuration: 0.05, thenDragTo: title.withOffset(CGVector(dx: 0, dy: -500)))
        XCTAssertTrue(app.staticTexts["Did you know?"].waitForExistence(timeout: 2))
        XCTAssertGreaterThan(app.staticTexts["Did you know?"].frame.minY, app.staticTexts["Exits only (1)"].frame.maxY)
        XCTAssertTrue(app.links.matching(NSPredicate(format: "label BEGINSWITH 'Source: '")).firstMatch.exists)
        saveScreenshot("building-card-facts")
    }

    @MainActor
    func testDoorsAreMarkedOnlyUpClose() {
        launch()
        let marks = app.descendants(matching: .any).matching(NSPredicate(format: "identifier BEGINSWITH 'door-'"))
        XCTAssertTrue(app.buttons["Search"].waitForExistence(timeout: 5))
        XCTAssertEqual(marks.count, 0, "no doors on a map of the whole campus")
        search(for: "mc")
        tapResult(beginningWith: "Mathematics & Computer")
        XCTAssertTrue(marks.firstMatch.waitForExistence(timeout: 3))
        XCTAssertLessThanOrEqual(marks.count, 8, "only those that are near and in sight")
        saveScreenshot("doors-up-close")
    }

    @MainActor
    func testTyposStillFindTheBuilding() {
        launch()
        search(for: "libary")
        tapResult(beginningWith: "Dana Porter Library")
        XCTAssertEqual(cardTitle(), "Dana Porter Library")
    }

    /// What's on a timetable, and what's inside a building.
    @MainActor
    func testRoomNumbersAndServicesFindTheirBuildings() {
        launch()
        search(for: "MC 4045")
        tapResult(beginningWith: "Mathematics & Computer")
        XCTAssertEqual(cardTitle(), "Mathematics & Computer")
        search(for: "coop")
        tapResult(beginningWith: "Tatham Centre, TC · Co-op")
        XCTAssertEqual(cardTitle(), "Tatham Centre")
    }

    @MainActor
    func testSearchSaysWhereTheMapDataIsFrom() {
        launch()
        app.buttons["Search"].tap()
        XCTAssertTrue(app.textFields["searchText"].waitForExistence(timeout: 5))
        app.swipeUp()
        XCTAssertTrue(app.links["OpenStreetMap contributors"].waitForExistence(timeout: 3))
        saveScreenshot("search-about")
    }

    @MainActor
    func testBuildingCardLeadsToADoorCard() {
        launch()
        search(for: "mc")
        tapResult(beginningWith: "Mathematics & Computer")
        app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "East entrance")).firstMatch.tap()
        XCTAssertEqual(cardTitle(), "East entrance")
        XCTAssertTrue(fact("Floor", is: "Floor 1").waitForExistence(timeout: 2))
        XCTAssertTrue(fact("Step-free access", is: "No").exists)
        XCTAssertFalse(app.images["doorPhoto"].exists, "a door without photos shows nothing in their place")
        saveScreenshot("door-card")
    }

    @MainActor
    func testAnEntranceShowsItsPhotoAndWhoTookIt() {
        launch()
        search(for: "dwe")
        tapResult(beginningWith: "Douglas Wright Engineering")
        app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Southwest entrance")).firstMatch.tap()
        XCTAssertTrue(app.images["doorPhoto"].firstMatch.waitForExistence(timeout: 2))
        XCTAssertTrue(app.links["photoCredit"].firstMatch.label.contains("CC BY-SA"))
        XCTAssertTrue(fact("Floor", is: "Floor 2").exists)
        let title = app.staticTexts["placeTitle"].coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5))
        title.press(forDuration: 0.05, thenDragTo: title.withOffset(CGVector(dx: 0, dy: -300)))
        saveScreenshot("door-card-photo")
    }

    /// A card's row, read out as its label and value together.
    @MainActor
    private func fact(_ label: String, is value: String) -> XCUIElement {
        app.staticTexts.matching(NSPredicate(format: "label == %@", "\(label), \(value)")).firstMatch
    }

    @MainActor
    func testSelectedPlacesAppearInRecents() {
        launch()
        search(for: "davis")
        tapResult(beginningWith: "William G. Davis Computer Research Centre")
        _ = cardTitle()
        app.buttons["Close"].tap()
        app.buttons["Search"].tap()
        XCTAssertTrue(app.staticTexts["Recent"].waitForExistence(timeout: 2))
        XCTAssertTrue(app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "William G. Davis")).firstMatch.exists)
        XCTAssertTrue(app.staticTexts["Popular Locations"].exists)
        saveScreenshot("search-empty")
    }

    @MainActor
    func testChoosingALocationOnTheMapDropsAPin() {
        launch()
        app.buttons["Search"].tap()
        app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Choose on map")).firstMatch.tap()
        let coordinate = app.staticTexts["pickerCoordinate"]
        XCTAssertTrue(coordinate.waitForExistence(timeout: 2))
        let before = coordinate.label
        app.swipeLeft()
        XCTAssertNotEqual(coordinate.label, before, "coordinates should follow the map")
        saveScreenshot("choose-on-map")
        app.buttons["Set Location"].tap()
        XCTAssertEqual(cardTitle(), "Dropped Pin")
    }

    @MainActor
    func testPickingAFloorOpensTheBuildingThere() {
        launch()
        search(for: "mc")
        tapResult(beginningWith: "Mathematics & Computer")
        _ = cardTitle()
        // The card lists every floor MC has.
        XCTAssertTrue(app.staticTexts["Basement, 1–6, Penthouse"].waitForExistence(timeout: 2))
        let floor = { (name: String) in self.app.buttons["floor-\(name)"] }
        XCTAssertFalse(floor("3").exists, "nothing to pick while buildings are closed")
        saveScreenshot("path-card-street")

        app.segmentedControls.buttons["Path"].tap()
        XCTAssertTrue(floor("3").waitForExistence(timeout: 3))
        XCTAssertTrue(floor("3").isSelected, "MC opens on floor 3")
        XCTAssertGreaterThan(floor("1").frame.minY, floor("6").frame.minY, "the top floor goes on top")
        saveScreenshot("floor-3")
        for name in ["5", "1"] {
            floor(name).tap()
            XCTAssertTrue(floor(name).isSelected)
            XCTAssertFalse(floor("3").isSelected)
            saveScreenshot("floor-\(name)")
        }

        // It's MC's picker, so it goes away with a look at all of campus, and floor 1 stays.
        app.buttons["Close"].tap()
        XCTAssertTrue(floor("1").isSelected)
        app.segmentedControls.buttons["Street"].tap()
        XCTAssertTrue(floor("1").waitForNonExistence(timeout: 3))
    }

    /// Dana Porter has more floors than fit above its card.
    @MainActor
    func testTheFloorPickerStaysAboveTheCardWithItsFloorInSight() {
        launch()
        search(for: "dp")
        tapResult(beginningWith: "Dana Porter Library")
        app.segmentedControls.buttons["Path"].tap()
        let first = app.buttons["floor-1"], top = app.buttons["floor-10"]
        XCTAssertTrue(first.waitForExistence(timeout: 3))
        XCTAssertTrue(first.isSelected && first.isHittable)
        XCTAssertLessThan(first.frame.maxY, app.staticTexts["placeTitle"].frame.minY)
        XCTAssertFalse(top.isHittable, "there isn't room for them all")
        app.buttons["floor-5"].swipeDown()
        top.tap()
        XCTAssertTrue(top.isSelected)
        saveScreenshot("floor-picker-tall")
        app.buttons["Close"].tap()
        sleep(1)  // the card slides away
        // Without the card there's room for them all. Tapped by where it is: XCTest goes on thinking
        // it's scrolled out of sight.
        XCTAssertGreaterThan(first.frame.minY, top.frame.maxY)
        first.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
        XCTAssertTrue(first.isSelected)
    }

    @MainActor
    func testBridgesAndTunnelsShowTheirFloorsAtEachEnd() {
        launch()
        showMCInPathMode()
        // The MC–C2 tunnel: MC floor 1 at one end, C2's basement at the other.
        let mc = app.staticTexts["floorBadge-conn-w183247348-0"]
        let c2 = app.staticTexts["floorBadge-conn-w183247348-1"]
        XCTAssertTrue(mc.waitForExistence(timeout: 2))
        XCTAssertEqual(mc.label, "MC floor 1")
        XCTAssertEqual(c2.label, "C2 floor B")
        saveScreenshot("path-mode")
    }

    @MainActor
    func testDraggingFromADoorMarkerStillMovesThePathMap() {
        launch()
        showMCInPathMode()
        app.pinch(withScale: 2.5, velocity: 2)  // doors are marked up close
        let door = app.otherElements.matching(NSPredicate(format: "identifier BEGINSWITH 'door-MC-'")).firstMatch
        XCTAssertTrue(door.waitForExistence(timeout: 2), "MC's doors should show in Path mode, up close")
        let label = pathLabel()
        let before = label.frame
        let start = door.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5))
        start.press(forDuration: 0.1, thenDragTo: start.withOffset(CGVector(dx: -120, dy: 0)), withVelocity: .slow, thenHoldForDuration: 0.3)
        XCTAssertLessThan(label.frame.midX - before.midX, -80, "the map should follow a drag that starts on a door")

        // A plain tap on a door still selects it.
        let tapped = app.otherElements.matching(NSPredicate(format: "identifier BEGINSWITH 'door-MC-'")).firstMatch
        let name = tapped.label
        // Markers don't take touches themselves (the map does), so tap the spot rather than the element.
        tapped.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
        XCTAssertEqual(cardTitle(), name)
    }

    @MainActor
    func testPathMapStopsWhenTheFingerLiftsButStreetMapGlides() {
        launch()
        showMCInPathMode()
        let travel = 140.0
        let pathMoved = horizontalShiftAfterFling(of: pathLabel(), travel: travel)
        XCTAssertEqual(pathMoved, -travel, accuracy: 25, "Path mode should stop where the finger lifts")

        app.segmentedControls.buttons["Street"].tap()
        let door = app.descendants(matching: .any).matching(NSPredicate(format: "identifier BEGINSWITH 'door-'")).firstMatch
        XCTAssertTrue(door.waitForExistence(timeout: 2))
        let streetMoved = horizontalShiftAfterFling(of: door, travel: travel)
        XCTAssertLessThan(streetMoved, -travel - 40, "Street mode should keep MapKit's glide")
    }

    @MainActor
    func testChoosingOnThePathMapDropsAPinOnAFloor() {
        launch()
        app.buttons["Search"].tap()
        app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Choose on map")).firstMatch.tap()
        XCTAssertTrue(app.staticTexts["pickerCoordinate"].waitForExistence(timeout: 2))
        app.segmentedControls["mapModePicker"].buttons["Path"].tap()
        sleep(2)  // let the pin snap into a building
        saveScreenshot("choose-on-path-map")
        app.buttons["Set Location"].tap()
        XCTAssertEqual(cardTitle(), "Dropped Pin")
    }

    // MARK: Helpers

    /// Selects MC (which frames it close enough for doors), closes its card and
    /// switches to the Path Map.
    @MainActor
    private func showMCInPathMode() {
        search(for: "mc")
        tapResult(beginningWith: "Mathematics & Computer")
        _ = cardTitle()
        app.buttons["Close"].tap()
        app.segmentedControls.buttons["Path"].tap()
        XCTAssertTrue(pathLabel().waitForExistence(timeout: 3))
        sleep(1)  // let the cross-fade finish
    }

    @MainActor
    private func pathLabel() -> XCUIElement {
        app.staticTexts["pathLabel-MC"]
    }

    /// Flings the map left from the middle of the screen and reports how far
    /// `element` ended up moving, in points, once everything settled.
    @MainActor
    private func horizontalShiftAfterFling(of element: XCUIElement, travel: Double) -> Double {
        let identifier = element.identifier
        let before = element.frame.midX
        let start = app.coordinate(withNormalizedOffset: CGVector(dx: 0.7, dy: 0.45))
        start.press(forDuration: 0.05, thenDragTo: start.withOffset(CGVector(dx: -travel, dy: 0)), withVelocity: .fast, thenHoldForDuration: 0)
        sleep(2)
        let after = app.descendants(matching: .any)[identifier]
        guard after.exists else { return -.infinity }  // glided clean off screen
        return after.frame.midX - before
    }

    @MainActor
    private func search(for text: String) {
        app.buttons["Search"].tap()
        let field = app.textFields["searchText"]
        XCTAssertTrue(field.waitForExistence(timeout: 2))
        field.typeText(text)
    }

    @MainActor
    private func tapResult(beginningWith title: String) {
        let row = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", title)).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 3), "no result \(title)")
        row.tap()
    }

    @MainActor
    private func cardTitle() -> String {
        let title = app.staticTexts["placeTitle"]
        XCTAssertTrue(title.waitForExistence(timeout: 3), "place card didn't open")
        return title.label
    }

    @MainActor
    private func assertSwipingDownLeavesTheCardOpen(titled title: String) {
        // A real drag, from the card's top to the bottom of the screen: a plain swipe on
        // the title scrolls the card's contents and leaves the card alone.
        for _ in 0..<2 {
            let grabber = app.staticTexts["placeTitle"].coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0))
            grabber.press(forDuration: 0.05, thenDragTo: app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 1)), withVelocity: .fast, thenHoldForDuration: 0)
            sleep(1)
        }
        XCTAssertEqual(cardTitle(), title)
    }

    @MainActor
    func testSwipingDownNeverClosesACard() {
        launch()
        search(for: "mc")
        tapResult(beginningWith: "Mathematics & Computer")
        assertSwipingDownLeavesTheCardOpen(titled: "Mathematics & Computer")

        let door = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "North entrance")).firstMatch
        XCTAssertTrue(door.waitForExistence(timeout: 3))
        door.tap()
        // From the card's smallest size, scrolling the row into view can use up the tap.
        if cardTitle() != "North entrance" { door.tap() }
        assertSwipingDownLeavesTheCardOpen(titled: "North entrance")

        app.buttons["Close"].tap()
        XCTAssertFalse(app.staticTexts["placeTitle"].waitForExistence(timeout: 1))

        app.buttons["Search"].tap()
        let chooseOnMap = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Choose on map")).firstMatch
        XCTAssertTrue(chooseOnMap.waitForExistence(timeout: 3))
        chooseOnMap.tap()
        XCTAssertTrue(app.buttons["Set Location"].waitForExistence(timeout: 3))
        sleep(1)
        app.buttons["Set Location"].tap()
        assertSwipingDownLeavesTheCardOpen(titled: "Dropped Pin")

        app.buttons["Close"].tap()
        XCTAssertFalse(app.staticTexts["placeTitle"].waitForExistence(timeout: 1))
    }

    /// A place low on the screen slides up into view when it's tapped. This one takes its time, and a
    /// drag on the way there has the map from then on.
    @MainActor
    func testADragTakesOverFromTheMapMovingByItself() {
        for mode in ["Street", "Path"] {
            launch(["-glideSeconds", "20"])
            app.segmentedControls["mapModePicker"].buttons[mode].tap()
            let label = app.staticTexts["pathLabel-PAS"]
            XCTAssertTrue(label.waitForExistence(timeout: 10))
            sleep(1)
            let start = label.frame
            app.coordinate(withNormalizedOffset: .zero).withOffset(CGVector(dx: start.midX, dy: start.midY)).tap()
            sleep(1)
            let moving = label.frame
            XCTAssertLessThan(moving.minY, start.minY - 4, "\(mode): the map didn't set off")

            app.coordinate(withNormalizedOffset: CGVector(dx: 0.3, dy: 0.35))
                .press(forDuration: 0.05, thenDragTo: app.coordinate(withNormalizedOffset: CGVector(dx: 0.3, dy: 0.45)), withVelocity: .slow, thenHoldForDuration: 0.3)
            let dragged = label.frame
            sleep(1)
            XCTAssertGreaterThan(dragged.minY, moving.minY, "\(mode): the map didn't follow the finger")
            XCTAssertEqual(label.frame.minY, dragged.minY, accuracy: 1, "\(mode): the map went on by itself")
            app.terminate()
        }
    }

    /// Needs Apple's search to answer, so it steps aside when there's no network.
    @MainActor
    func testSwipingDownDoesntCloseAnAppleMapsPlaceCard() throws {
        launch()
        search(for: "tim hortons")
        let result = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", "Tim Hortons")).firstMatch
        try XCTSkipUnless(result.waitForExistence(timeout: 10), "Apple's search didn't answer")
        result.tap()
        let title = cardTitle()
        assertSwipingDownLeavesTheCardOpen(titled: title)
    }

    @MainActor
    private func dismissLocationPromptIfShown() {
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let allow = springboard.alerts.buttons["Allow While Using App"]
        if allow.waitForExistence(timeout: 3) { allow.tap() }
    }

    @MainActor
    private func saveScreenshot(_ name: String) {
        guard let directory = ProcessInfo.processInfo.environment["SCREENSHOT_DIR"] else { return }
        sleep(1)  // let sheet and camera animations settle
        let url = URL(fileURLWithPath: directory).appendingPathComponent("\(name).png")
        try? XCUIScreen.main.screenshot().pngRepresentation.write(to: url)
    }
}
