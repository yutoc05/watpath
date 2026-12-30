import CampusModel
import Routing
import SwiftUI

/// Which building and floor the walker is on, right under the progress bar. One short line,
/// since the map around it already has the buildings' full names.
struct NavigationPlaceLabel: View {
    let model: AppModel
    /// The disc grows with the text, as the symbol on it does.
    @ScaledMetric(relativeTo: .subheadline) private var disc = 22

    var body: some View {
        if let place = model.navigationStatus?.place {
            let words = words(for: place)
            HStack(spacing: 7) {
                Image(systemName: words.symbol)
                    .font(.caption2.weight(.bold))
                    .foregroundStyle(words.swatch.ink)
                    .frame(width: disc, height: disc)
                    .background(words.swatch.fill, in: .circle)
                    .contentTransition(.symbolEffect(.replace))
                Text(words.title).fontWeight(.bold)
                if let detail = words.detail { Text(detail) }
            }
            .font(.subheadline.monospacedDigit())
            .lineLimit(1)
            .contentTransition(.numericText())
            .padding(.leading, 6)
            .padding(.trailing, 14)
            .padding(.vertical, 5)
            .glassEffect(.regular, in: .capsule)
            .animation(.snappy, value: place)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(words.spoken)
            .accessibilityIdentifier("navigationPlace")
        }
    }

    private struct Words {
        var symbol: String
        var title: String
        var detail: String?
        var spoken: String
        var swatch = Swatch.gold
    }

    private func words(for place: RoutePlace) -> Words {
        switch place {
        case .floor(let level):
            Words(symbol: "building.2.fill", title: level.building, detail: "Floor \(level.floor)", spoken: "\(name(level.building)), floor \(level.floor)", swatch: swatch(level.building))
        case .stairs(let building, let from, let to):
            Words(symbol: "figure.stairs", title: building, detail: "Floor \(from) → \(to)", spoken: "\(name(building)), stairs from floor \(from) to \(to)", swatch: swatch(building))
        case .bridge(let from, let to):
            Words(symbol: "arrow.left.and.right", title: "Bridge", detail: "\(from) → \(to)", spoken: "Bridge from \(name(from)) to \(name(to))")
        case .tunnel(let from, let to):
            Words(symbol: "arrow.left.and.right", title: "Tunnel", detail: "\(from) → \(to)", spoken: "Tunnel from \(name(from)) to \(name(to))")
        case .outside:
            Words(symbol: "tree.fill", title: "Outside", spoken: "Outside")
        }
    }

    private func swatch(_ code: String) -> Swatch {
        model.campus.building(code: code)?.swatch ?? .gold
    }

    private func name(_ code: String) -> String {
        model.campus.building(code: code)?.name ?? code
    }
}
