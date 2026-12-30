import CampusModel
import Routing
import SwiftUI

/// The sheet below the two stops: the routes between them.
struct DirectionsSheet: View {
    /// Room for the first route and the top of the next.
    static let height = 290.0
    static let noRoutesHeight = 100.0

    let model: AppModel
    /// The list last shown, which stays while the sheet slides away for navigation or a search.
    @State private var shownRoutes: (routes: [Route], selected: Route.ID)?

    var body: some View {
        switch model.directions.step {
        case .routes(let routes, let selected):
            RouteList(model: model, routes: routes, selected: selected)
                .onAppear { shownRoutes = (routes, selected) }
                .onChange(of: routes) { shownRoutes = (routes, selected) }
                .onChange(of: selected) { shownRoutes = (routes, selected) }
        case .noRoutes:
            Text(noRoutesMessage)
                .accessibilityIdentifier("noRoutesMessage")
                .padding(20)
                .padding(.top, 8)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        case .findingRoutes:
            ProgressView("Finding routes")
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        default:
            if let shownRoutes {
                RouteList(model: model, routes: shownRoutes.routes, selected: shownRoutes.selected)
            }
        }
    }

    private var noRoutesMessage: String {
        if model.directions.origin == model.directions.destination {
            return "You're already there."
        }
        return "That's too far from main campus for WatPath to find a way."
    }
}

/// The routes on offer, scrolling under a fixed header so the card can stay small and
/// leave the map in view. Picking one shows it on the map.
private struct RouteList: View {
    let model: AppModel
    let routes: [Route]
    let selected: Route.ID

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(routes.count == 1 ? "1 route" : "\(routes.count) routes")
                .font(.title3.bold())
                .accessibilityIdentifier("routesTitle")
                .padding(.horizontal, 20)
                .padding(.top, 22)
            ScrollView {
                VStack(spacing: 12) {
                    ForEach(routes) { route in
                        RouteRow(route: route, isSelected: route.id == selected) {
                            model.selectRoute(route.id)
                        } start: {
                            model.startRoute(route.id)
                        }
                    }
                }
                .padding(.horizontal, 20)
                .padding(.bottom, 20)
            }
            .scrollIndicators(.visible)
            .scrollIndicatorsFlash(onAppear: true)
        }
    }
}

private struct RouteRow: View {
    /// Room on the row's last lines for the Start button.
    @ScaledMetric private var startButtonWidth = 84.0

    let route: Route
    let isSelected: Bool
    let select: () -> Void
    let start: () -> Void

    var body: some View {
        Button(action: select) {
            VStack(alignment: .leading, spacing: 8) {
                HStack(alignment: .firstTextBaseline) {
                    Text(route.label.rawValue).font(.headline).minimumScaleFactor(0.6)
                    Spacer()
                    Text(route.durationText).font(.title3.bold().monospacedDigit()).layoutPriority(1)
                }
                .lineLimit(1)
                InsideBar(fraction: route.insideFraction)
                HStack {
                    Text("\(route.percentInside)% inside")
                    Spacer()
                    Text(Route.distanceText(route.distance)).monospacedDigit()
                }
                .font(.subheadline)
                VStack(alignment: .leading, spacing: 8) {
                    Text("Inside \(Route.distanceText(route.insideLength)) · Outside \(Route.distanceText(route.outsideLength))")
                    if !route.detailText.isEmpty {
                        Text(route.detailText).lineLimit(1)
                    }
                }
                .font(.footnote)
                .foregroundStyle(.secondary)
                .padding(.trailing, startButtonWidth)
            }
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(.fill.tertiary, in: .rect(cornerRadius: 16))
            .overlay {
                if isSelected {
                    RoundedRectangle(cornerRadius: 16).strokeBorder(.tint, lineWidth: 2)
                }
            }
            .contentShape(.rect(cornerRadius: 16))
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(route.accessibilityText)
        .accessibilityAddTraits(isSelected ? [.isButton, .isSelected] : .isButton)
        .accessibilityIdentifier("route-\(route.id)")
        .overlay(alignment: .bottomTrailing) {
            Button("Start", action: start)
                .mainButton()
                .accessibilityIdentifier("start-\(route.id)")
                .accessibilityLabel("Start \(route.label.rawValue)")
                .padding(12)
        }
    }
}

/// How much of a route is indoors, as a small bar.
private struct InsideBar: View {
    let fraction: Double

    var body: some View {
        GeometryReader { proxy in
            ZStack(alignment: .leading) {
                Capsule().fill(Color(Palette.gray))
                Capsule().fill(Color(Palette.gold)).frame(width: proxy.size.width * fraction)
            }
        }
        .frame(height: 6)
        .accessibilityHidden(true)
    }
}

extension Route {
    var durationText: String { Self.durationText(seconds) }

    static func durationText(_ seconds: Double) -> String {
        "\(max(1, Int((seconds / 60).rounded()))) min"
    }

    /// Never rounds up to 100, which would claim there's no time outside at all.
    var percentInside: Int {
        outsideLength == 0 ? 100 : min(99, Int((insideFraction * 100).rounded()))
    }

    /// The buildings it passes through and any floors to change.
    var detailText: String {
        var parts: [String] = []
        if !buildings.isEmpty { parts.append("Via \(buildings.joined(separator: ", "))") }
        let floors = Int(storeys.rounded(.up))
        if floors > 0 { parts.append(floors == 1 ? "1 floor" : "\(floors) floors") }
        return parts.joined(separator: " · ")
    }

    var accessibilityText: String {
        "\(label.rawValue), \(durationText), \(Route.distanceText(distance)), \(percentInside)% inside"
    }

    static func distanceText(_ meters: Double) -> String {
        if meters < 1_000 { return "\(Int((meters / 10).rounded()) * 10) m" }
        return String(format: "%.1f km", meters / 1_000)
    }
}
