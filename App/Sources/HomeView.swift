import CampusModel
import SwiftUI

/// Loads the campus bundle once at launch.
struct RootView: View {
    @State private var model: Result<AppModel, any Error> = Result {
        guard let url = Bundle.main.url(forResource: "CampusBundle", withExtension: nil) else {
            throw CocoaError(.fileNoSuchFile)
        }
        return AppModel(campus: try CampusBundle.load(from: url), bundleURL: url)
    }

    var body: some View {
        switch model {
        case .success(let model):
            HomeView(model: model)
        case .failure(let error):
            ContentUnavailableView("Campus map unavailable", systemImage: "map", description: Text(error.localizedDescription))
        }
    }
}

struct HomeView: View {
    /// Above and below the bar at the top.
    private static let barMargin = 8.0

    @Bindable var model: AppModel
    @State private var cardDetent = PresentationDetent.height(AppModel.cardPeekHeight)
    @State private var screenHeight = 844.0

    var body: some View {
        ZStack {
            CampusMapView(model: model)
                .ignoresSafeArea()
            if model.activity == .pickingLocation {
                LocationPickerOverlay(model: model)
            }
        }
        .overlay(alignment: .top) { topControls }
        .overlay(alignment: .bottom) {
            if model.activity == .navigating {
                NavigationCard(model: model)
                    .dynamicTypeSize(...DynamicTypeSize.accessibility2)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
            }
        }
        .overlay {
            if model.activity == .searching {
                SearchPanel(model: model, stop: model.directions.stopBeingChosen)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
            }
        }
        .sheet(isPresented: isShowingSheet) {
            Group {
                if model.activity == .directions {
                    DirectionsSheet(model: model)
                } else {
                    PlaceCard(model: model)
                }
            }
            .presentationDetents(detents, selection: detent)
            // Naming a size the sheet doesn't have would shut off everything behind it.
            .presentationBackgroundInteraction(detents.contains(.medium) ? .enabled(upThrough: .medium) : .enabled)
            .presentationDragIndicator(.visible)
            .presentationContentInteraction(model.routePreview == nil ? .automatic : .scrolls)
            .interactiveDismissDisabled()
        }
        .animation(.snappy, value: model.activity)
        .animation(.snappy, value: floorPickerBuilding?.code)
        .onChange(of: model.activity) { _, activity in
            // Left alone, the keyboard stays up until the search has slid away, nearly a
            // second later.
            if activity != .searching { UIApplication.shared.dismissKeyboard() }
        }
        .onGeometryChange(for: Double.self) { proxy in
            proxy.size.height + proxy.safeAreaInsets.top + proxy.safeAreaInsets.bottom
        } action: { screenHeight = $0 }
        .onChange(of: detent.wrappedValue, initial: true) { updateCardHeight() }
        .onChange(of: screenHeight) { updateCardHeight() }
        .onChange(of: model.directions.isActive) {
            // Directions start with the card small, for the map between it and the two stops, and
            // so does the place card after them.
            cardDetent = .height(AppModel.cardPeekHeight)
        }
        .onChange(of: model.selection == nil) { _, isEmpty in
            // A new selection always opens the card at its smallest size.
            if isEmpty { cardDetent = .height(AppModel.cardPeekHeight) }
        }
        .task { model.requestLocationPermission() }
    }

    /// The bar for what's going on, with the map's own switches below it.
    private var topControls: some View {
        VStack(alignment: .leading, spacing: 2 * Self.barMargin) {
            Group {
                switch model.activity {
                case .browsing: SearchField { model.beginSearch() }
                case .pickingLocation: LocationPickerBar(model: model, stop: model.directions.stopBeingChosen)
                case .directions: DirectionsPanel(model: model)
                case .navigating:
                    NavigationPlaceLabel(model: model)
                        .frame(maxWidth: .infinity)
                        .padding(.top, NavigationOverlayView.progressHeight + Self.barMargin)
                        // A drag that starts here still walks.
                        .allowsHitTesting(false)
                case .searching: EmptyView()
                }
            }
            .onGeometryChange(for: Double.self) { $0.size.height } action: { model.topClearance = $0 + 2 * Self.barMargin }
            .transition(.opacity)
            if [.browsing, .pickingLocation, .directions].contains(model.activity) {
                MapModePicker(mode: $model.mapMode)
            }
            if let building = floorPickerBuilding {
                FloorPicker(building: building, floor: model.floor(of: building)) { model.showFloor($0, in: building.code) }
                    .transition(.opacity.combined(with: .scale(scale: 0.9, anchor: .topLeading)))
            }
        }
        .padding(.horizontal, 2 * Self.barMargin)
        .padding(.top, Self.barMargin)
        .padding(.bottom, bottomClearance)
        .frame(maxWidth: .infinity, alignment: .leading)
        // Any bigger, and what's over the map would leave little of it. The cards and lists go on growing.
        .dynamicTypeSize(...DynamicTypeSize.accessibility2)
    }

    /// How much of the bottom of the screen is taken, which the floor picker stops short of.
    private var bottomClearance: Double {
        if isShowingSheet.wrappedValue { return model.cardHeight + Self.barMargin }
        return model.activity == .pickingLocation ? LocationPickerOverlay.buttonClearance : Self.barMargin
    }

    /// The building whose floors can be picked, if there's one in view with more than one.
    private var floorPickerBuilding: Building? {
        guard model.mapMode == .path, [.browsing, .directions, .pickingLocation].contains(model.activity),
              let building = model.focusedBuilding.flatMap(model.campus.building(code:)), building.drawnFloors.count > 1
        else { return nil }
        return building
    }

    private func updateCardHeight() {
        model.cardHeight = switch detent.wrappedValue {
        case .medium: screenHeight / 2
        case .large: screenHeight
        case .height(DirectionsSheet.height): DirectionsSheet.height
        case .height(DirectionsSheet.noRoutesHeight): DirectionsSheet.noRoutesHeight
        default: AppModel.cardPeekHeight
        }
    }

    private var detents: Set<PresentationDetent> {
        switch model.directions.step {
        case .idle, .routes: [smallestDetent, .medium, .large]
        default: [smallestDetent]
        }
    }

    private var smallestDetent: PresentationDetent {
        switch model.directions.step {
        case .idle: .height(AppModel.cardPeekHeight)
        case .noRoutes: .height(DirectionsSheet.noRoutesHeight)
        default: .height(DirectionsSheet.height)
        }
    }

    /// The sheet's size. It stays what the user last made it for as long as that's an
    /// option, and otherwise is the smallest there is.
    private var detent: Binding<PresentationDetent> {
        Binding(
            get: { detents.contains(cardDetent) ? cardDetent : smallestDetent },
            set: { cardDetent = $0 }
        )
    }

    /// The sheet shows while browsing with something selected, and through directions,
    /// other than while the map or the search takes over. Dragging can only resize it:
    /// its X closes it. SwiftUI still reports the sheet closing when something else takes
    /// over, which needs no answer here.
    private var isShowingSheet: Binding<Bool> {
        Binding(
            get: {
                switch model.activity {
                case .browsing: model.selection != nil
                case .directions: model.directions.step != .choosingStops
                default: false
                }
            },
            set: { _ in }
        )
    }
}
