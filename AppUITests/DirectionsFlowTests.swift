import CoreLocation
import XCTest

/// Getting directions, driven through the real UI. Set TEST_RUNNER_SCREENSHOT_DIR
/// when running xcodebuild to also save screenshots.
final class DirectionsFlowTests: XCTestCase {
    private var app: XCUIApplication!

    override func setUpWithError() throws {
        continueAfterFailure = false
    }

    /// How each flow ended, which is the first thing to see when one fails.
    @MainActor
    override func tearDown() async throws {
        if app != nil { save("end-\(name.replacingOccurrences(of: " ", with: "-"))") }
        try await super.tearDown()
    }

    /// `location` is where the simulated phone is, if anywhere.
    @MainActor
    private func launch(at location: CLLocation? = nil) {
        // Off campus unless a test says otherwise: a simulated location outlives the test that set it.
        XCUIDevice.shared.location = XCUILocation(location: location ?? CLLocation(latitude: 43.6426, longitude: -79.3871))
        app = XCUIApplication()
        app.launchArguments = ["-resetRecents"]
        app.launch()
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        let allow = springboard.alerts.buttons["Allow While Using App"]
        if allow.waitForExistence(timeout: 3) { allow.tap() }
    }

    /// The pin's coordinate, as the picker shows it.
    @MainActor
    private func pinned() -> (latitude: Double, longitude: Double) {
        let parts = app.staticTexts["pickerCoordinate"].label.split(separator: ",").compactMap { Double($0.trimmingCharacters(in: .whitespaces)) }
        XCTAssertEqual(parts.count, 2)
        return (parts[0], parts[1])
    }

    @MainActor
    private func openBuilding(_ query: String, named name: String) {
        app.buttons["Search"].tap()
        let field = app.textFields["searchText"]
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.typeText(query)
        let result = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", name)).firstMatch
        XCTAssertTrue(result.waitForExistence(timeout: 5))
        result.tap()
        XCTAssertTrue(app.buttons["directionsButton"].waitForExistence(timeout: 5))
    }

    /// Searches for one of the stops and picks what's found.
    @MainActor
    private func set(_ field: String, to query: String, named name: String) {
        tap(field)
        let text = app.textFields["searchText"]
        XCTAssertTrue(text.waitForExistence(timeout: 5))
        text.typeText(query)
        row(name).tap()
    }

    /// The search row that starts with `label`.
    @MainActor
    private func row(_ label: String) -> XCUIElement {
        let row = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", label)).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 5), "\(label) never appeared")
        return row
    }

    /// What a field at the top says.
    @MainActor
    private func value(of field: String) -> String {
        let button = app.buttons[field]
        XCTAssertTrue(button.waitForExistence(timeout: 5), "\(field) never appeared")
        return button.value as? String ?? ""
    }

    /// Opens "Choose on map" for one of the stops.
    @MainActor
    private func pickOnMap(_ field: String) {
        tap(field)
        row("Choose on map").tap()
        XCTAssertTrue(app.staticTexts["pickerCoordinate"].waitForExistence(timeout: 5))
        sleep(2)
    }

    @MainActor
    private func tap(_ identifier: String) {
        let button = app.buttons[identifier]
        XCTAssertTrue(button.waitForExistence(timeout: 5), "\(identifier) never appeared")
        button.tap()
    }

    @MainActor
    private func save(_ name: String) {
        guard let directory = ProcessInfo.processInfo.environment["SCREENSHOT_DIR"] else { return }
        let url = URL(fileURLWithPath: directory).appendingPathComponent("\(name).png")
        try? FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try? app.screenshot().pngRepresentation.write(to: url)
    }

    @MainActor
    func testEveryPlaceCardOffersDirections() {
        launch()
        openBuilding("dana", named: "Dana Porter Library")
        save("place-card-directions")
        tap("directionsButton")
        // Off campus there's nowhere to start from yet.
        XCTAssertEqual(value(of: "originField"), "Choose starting point")
        XCTAssertEqual(value(of: "destinationField"), "Dana Porter Library")
        XCTAssertFalse(app.staticTexts["routesTitle"].exists)
        saveAfterTheMapSettles("stops-no-start")
    }

    @MainActor
    func testRouteListShowsChoicesWithTheirNumbers() {
        launch()
        openBuilding("slc", named: "Student Life Centre")
        tap("directionsButton")
        set("originField", to: "qnc", named: "Mike & Ophelia Lazaridis Quantum-Nano Centre")

        let fastest = app.buttons["route-0"]
        XCTAssertTrue(fastest.waitForExistence(timeout: 5))
        XCTAssertTrue(fastest.label.hasPrefix("Fastest,"), fastest.label)
        let indoor = app.buttons["route-1"]
        XCTAssertTrue(indoor.exists)
        XCTAssertTrue(indoor.label.hasPrefix("Most indoor,"), indoor.label)
        XCTAssertTrue(indoor.label.hasSuffix("100% inside"), indoor.label)
        XCTAssertEqual(value(of: "originField"), "Mike & Ophelia Lazaridis Quantum-Nano Centre")
        saveAfterTheMapSettles("routes-street")

        indoor.tap()
        XCTAssertTrue(app.buttons["route-1"].isSelected)
        saveAfterTheMapSettles("routes-second-selected")

        app.segmentedControls["mapModePicker"].buttons["Path"].tap()
        saveAfterTheMapSettles("routes-path")
    }

    @MainActor
    func testDirectionsStartFromYourLocationOnCampus() {
        launch(at: CLLocation(latitude: 43.4695, longitude: -80.5445))  // outside, south of QNC
        openBuilding("davis", named: "William G. Davis Computer Research Centre")
        tap("directionsButton")
        XCTAssertTrue(app.buttons["route-0"].waitForExistence(timeout: 5))
        XCTAssertEqual(value(of: "originField"), "Your location")
        saveAfterTheMapSettles("routes-from-your-location")
    }

    @MainActor
    func testEachFieldOffersItsOwnChoices() {
        launch(at: CLLocation(latitude: 43.4695, longitude: -80.5445))
        openBuilding("slc", named: "Student Life Centre")
        app.buttons["Close"].tap()
        openBuilding("davis", named: "William G. Davis Computer Research Centre")
        tap("directionsButton")
        XCTAssertTrue(app.buttons["route-0"].waitForExistence(timeout: 5))

        tap("originField")
        XCTAssertTrue(row("Your location").isEnabled)
        XCTAssertTrue(row("Choose on map").exists)
        XCTAssertTrue(app.staticTexts["Recent"].exists)
        XCTAssertTrue(row("Student Life Centre").exists)
        XCTAssertEqual(app.textFields["searchText"].placeholderValue, "Choose starting point")
        // Not where you're already going, and nothing but what was asked for.
        XCTAssertFalse(app.collectionViews.buttons.matching(NSPredicate(format: "label BEGINSWITH 'William G. Davis'")).firstMatch.exists)
        XCTAssertFalse(app.staticTexts["Popular Locations"].exists)
        save("start-choices")
        app.buttons["Back"].tap()

        // Going back changes nothing.
        XCTAssertTrue(app.buttons["route-0"].waitForExistence(timeout: 5))
        tap("destinationField")
        XCTAssertTrue(row("Choose on map").exists)
        XCTAssertTrue(app.staticTexts["Recent"].exists)
        XCTAssertEqual(app.textFields["searchText"].placeholderValue, "Choose destination")
        XCTAssertFalse(app.collectionViews.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Your location'")).firstMatch.exists)
        XCTAssertFalse(app.collectionViews.buttons.matching(NSPredicate(format: "label BEGINSWITH 'William G. Davis'")).firstMatch.exists)
        save("destination-choices")
        row("Student Life Centre").tap()
        XCTAssertTrue(app.buttons["route-0"].waitForExistence(timeout: 5))
        XCTAssertEqual(value(of: "destinationField"), "Student Life Centre")
        XCTAssertEqual(value(of: "originField"), "Your location")
    }

    @MainActor
    func testSwappingTheStopsFindsTheWayBack() {
        launch()
        openBuilding("slc", named: "Student Life Centre")
        tap("directionsButton")
        set("originField", to: "mc", named: "Mathematics & Computer")
        XCTAssertTrue(app.buttons["route-0"].waitForExistence(timeout: 5))
        app.buttons["Swap start and destination"].tap()
        XCTAssertEqual(value(of: "originField"), "Student Life Centre")
        XCTAssertEqual(value(of: "destinationField"), "Mathematics & Computer")
        XCTAssertTrue(app.buttons["route-0"].waitForExistence(timeout: 5))
        saveAfterTheMapSettles("routes-swapped")
    }

    @MainActor
    func testEitherStopCanBeChosenOnTheMap() {
        launch()
        openBuilding("slc", named: "Student Life Centre")
        tap("directionsButton")
        pickOnMap("originField")
        XCTAssertEqual(app.staticTexts["pickerTitle"].label, "Choose starting point")
        save("start-pin-street")
        app.buttons["Set Location"].tap()
        XCTAssertTrue(app.buttons["route-0"].waitForExistence(timeout: 5))
        XCTAssertEqual(value(of: "originField"), "Dropped Pin")

        // The pin starts on the place it's about to replace, and the map can be switched under it.
        pickOnMap("destinationField")
        XCTAssertEqual(app.staticTexts["pickerTitle"].label, "Choose destination")
        app.segmentedControls["mapModePicker"].buttons["Path"].tap()
        XCTAssertTrue(app.descendants(matching: .any)["floorPicker"].waitForExistence(timeout: 5))
        saveAfterTheMapSettles("destination-pin-path")
        app.buttons["Set Location"].tap()
        XCTAssertTrue(app.buttons["route-0"].waitForExistence(timeout: 5))
        XCTAssertEqual(value(of: "destinationField"), "Dropped Pin")
        saveAfterTheMapSettles("routes-between-pins")
    }

    @MainActor
    func testInThePathMapThePinSlidesToSomewhereWalkable() {
        launch()
        openBuilding("slc", named: "Student Life Centre")
        tap("directionsButton")
        pickOnMap("originField")
        // The ground between SLC and Health Services is empty, so drag the map up until the pin is
        // over it, about 43.4709. SLC's lines end north of 43.4712, and Health Services south of 43.4708.
        app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.8))
            .press(forDuration: 0.1, thenDragTo: app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.65)), withVelocity: .slow, thenHoldForDuration: 0.3)
        sleep(2)
        let gap = 43.4708...43.4712
        let street = pinned().latitude
        // In the Street Map it stays where it's put, and the Path Map finds the nearest hall.
        app.segmentedControls["mapModePicker"].buttons["Path"].tap()
        sleep(2)
        let latitude = pinned().latitude
        XCTAssertTrue(gap.contains(street), "the drag should end between the buildings, not at \(street)")
        XCTAssertFalse(gap.contains(latitude), "the pin stayed in the black, at \(latitude)")
        // The floors on offer are those of the building under the pin, not of the destination.
        // Health Services has no halls drawn, so there are none.
        XCTAssertLessThan(latitude, gap.lowerBound, "the nearest building should be Health Services")
        XCTAssertFalse(app.descendants(matching: .any)["floorPicker"].exists)
        saveAfterTheMapSettles("start-pin-snapped")
        app.buttons["Set Location"].tap()
        XCTAssertTrue(app.buttons["route-0"].waitForExistence(timeout: 5))
    }

    @MainActor
    func testThePinStartsWhereYouAre() {
        launch(at: CLLocation(latitude: 43.47216, longitude: -80.54396))  // inside MC
        openBuilding("slc", named: "Student Life Centre")
        tap("directionsButton")
        XCTAssertTrue(app.buttons["route-0"].waitForExistence(timeout: 5))
        pickOnMap("originField")
        sleep(1)
        let pin = pinned()
        XCTAssertEqual(pin.latitude, 43.47216, accuracy: 0.0002)
        XCTAssertEqual(pin.longitude, -80.54396, accuracy: 0.0002)
    }

    @MainActor
    func testAPlaceTooFarFromCampusHasNoRoute() {
        launch()
        openBuilding("slc", named: "Student Life Centre")
        tap("directionsButton")
        tap("originField")
        row("Your location").tap()
        XCTAssertTrue(app.staticTexts["noRoutesMessage"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.staticTexts["noRoutesMessage"].label.hasPrefix("That's too far"))
        saveAfterTheMapSettles("no-routes")
        // The stops are still there to change.
        set("originField", to: "mc", named: "Mathematics & Computer")
        XCTAssertTrue(app.buttons["route-0"].waitForExistence(timeout: 5))
    }

    @MainActor
    func testTheToggleSitsBelowWhateverIsAtTheTop() {
        launch()
        let toggle = app.segmentedControls["mapModePicker"]
        XCTAssertTrue(toggle.waitForExistence(timeout: 5))
        let usual = toggle.frame
        XCTAssertGreaterThan(usual.minY, app.buttons["Search"].frame.maxY)

        openBuilding("davis", named: "William G. Davis Computer Research Centre")
        tap("directionsButton")
        XCTAssertTrue(app.buttons["destinationField"].waitForExistence(timeout: 5))
        sleep(1)
        XCTAssertGreaterThan(toggle.frame.minY, app.buttons["destinationField"].frame.maxY)

        pickOnMap("originField")
        XCTAssertGreaterThan(toggle.frame.minY, app.staticTexts["pickerCoordinate"].frame.maxY)
        XCTAssertTrue(toggle.isHittable)

        app.buttons["Back"].tap()
        XCTAssertTrue(app.textFields["searchText"].waitForExistence(timeout: 5))
        app.buttons["Back"].tap()
        // Closing directions brings the search bar back, with the toggle where it was.
        tap("Close Directions")
        XCTAssertTrue(app.buttons["directionsButton"].waitForExistence(timeout: 5))
        sleep(1)
        XCTAssertEqual(toggle.frame.minY, usual.minY, accuracy: 1)
    }

    @MainActor
    func testRoutesScrollInsideTheCard() {
        launch()
        openBuilding("hh", named: "J.G. Hagey Hall of the Humanities")
        tap("directionsButton")
        set("originField", to: "davis", named: "William G. Davis Computer Research Centre")
        let last = app.buttons["route-3"]
        XCTAssertTrue(last.waitForExistence(timeout: 5))
        sleep(1)
        let title = app.staticTexts["routesTitle"]
        XCTAssertEqual(title.label, "4 routes")
        let cardTop = title.frame.minY
        let before = last.frame.minY
        app.buttons["route-0"].swipeUp()
        sleep(1)
        XCTAssertEqual(title.frame.minY, cardTop, accuracy: 1, "the card moved instead of its routes")
        XCTAssertLessThan(last.frame.minY, before, "the routes didn't scroll")
        save("routes-scrolled")

        // The header still resizes the card, but dragging it down never closes it.
        func dragHeader(to height: CGFloat) {
            title.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0))
                .press(forDuration: 0.05, thenDragTo: app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: height)), withVelocity: .fast, thenHoldForDuration: 0)
            sleep(1)
        }
        dragHeader(to: 0.5)
        XCTAssertLessThan(title.frame.minY, cardTop - 40, "the card didn't grow")
        save("routes-larger")
        for _ in 0..<2 { dragHeader(to: 1) }
        XCTAssertTrue(title.exists, "dragging closed the card")
        XCTAssertEqual(title.frame.minY, cardTop, accuracy: 1, "the card didn't shrink back")
    }

    @MainActor
    func testGoingBackAndOut() {
        launch()
        openBuilding("slc", named: "Student Life Centre")
        tap("directionsButton")
        pickOnMap("originField")
        app.buttons["Back"].tap()
        XCTAssertTrue(app.textFields["searchText"].waitForExistence(timeout: 5))
        app.buttons["Back"].tap()
        XCTAssertEqual(value(of: "destinationField"), "Student Life Centre")
        app.buttons["Close Directions"].tap()
        // Back at the place card, with the place still selected.
        XCTAssertTrue(app.buttons["directionsButton"].waitForExistence(timeout: 5))
        XCTAssertEqual(app.staticTexts["placeTitle"].label, "Student Life Centre")
    }

    @MainActor
    func testTheSamePlaceTwiceHasNoRoute() {
        launch()
        openBuilding("mc", named: "Mathematics & Computer")
        tap("directionsButton")
        set("originField", to: "mc", named: "Mathematics & Computer")
        XCTAssertTrue(app.staticTexts["noRoutesMessage"].waitForExistence(timeout: 5))
        XCTAssertEqual(app.staticTexts["noRoutesMessage"].label, "You're already there.")
    }

    @MainActor
    func testTappingTheMapDoesntChangeTheDestination() {
        launch()
        openBuilding("davis", named: "William G. Davis Computer Research Centre")
        tap("directionsButton")
        set("originField", to: "mc", named: "Mathematics & Computer")
        XCTAssertTrue(app.buttons["route-0"].waitForExistence(timeout: 5))
        app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.45)).tap()
        sleep(1)
        XCTAssertTrue(app.buttons["route-0"].exists)
        XCTAssertEqual(value(of: "destinationField"), "William G. Davis Computer Research Centre")
    }

    @MainActor
    private func saveAfterTheMapSettles(_ name: String) {
        sleep(2)
        save(name)
    }
}
