import SwiftUI

extension AppModel.Stop {
    /// What its field says while it's empty.
    var prompt: String {
        switch self {
        case .origin: "Choose starting point"
        case .destination: "Choose destination"
        }
    }
}

/// The bar at the top throughout directions: where you're starting from and where you're
/// going, each a field that opens the search for it.
struct DirectionsPanel: View {
    private static let fieldHeight = 44.0
    private static let fieldSpacing = 8.0

    let model: AppModel

    var body: some View {
        HStack(alignment: .top, spacing: 4) {
            barButton("Close Directions", systemImage: "chevron.left") { model.endDirections() }
            markers
            VStack(spacing: Self.fieldSpacing) {
                field(.origin)
                field(.destination)
            }
            .padding(.leading, 6)
            barButton("Swap start and destination", systemImage: "arrow.up.arrow.down") { model.swapStops() }
                .frame(maxHeight: .infinity)
        }
        .fixedSize(horizontal: false, vertical: true)
        .padding(.vertical, 10)
        .padding(.horizontal, 4)
        .glassEffect(.regular, in: .rect(cornerRadius: 26))
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("directionsPanel")
    }

    private func barButton(_ title: String, systemImage: String, action: @escaping () -> Void) -> some View {
        Button(title, systemImage: systemImage, action: action)
            .labelStyle(.iconOnly)
            .fontWeight(.semibold)
            .foregroundStyle(.primary)
            .frame(width: 40, height: Self.fieldHeight)
            .contentShape(.rect)
    }

    /// A dot for the start and a pin for the end, each beside its field, with dots between them.
    private var markers: some View {
        VStack(spacing: Self.fieldSpacing) {
            Group {
                if case .currentLocation = model.directions.origin {
                    Circle().fill(.blue).stroke(.white, lineWidth: 2)
                } else {
                    Circle().strokeBorder(.secondary, lineWidth: 3)
                }
            }
            .frame(width: 14, height: 14)
            .frame(height: Self.fieldHeight)
            Image(systemName: "mappin.circle.fill")
                .font(.system(size: 19))
                .foregroundStyle(.white, .red)
                .frame(height: Self.fieldHeight)
        }
        .overlay {
            VStack(spacing: 4) {
                ForEach(0..<3, id: \.self) { _ in Circle().fill(.secondary).frame(width: 3, height: 3) }
            }
        }
        .frame(width: 20)
        .accessibilityHidden(true)
    }

    private func field(_ stop: AppModel.Stop) -> some View {
        let place = model.directions[stop]?.summary(in: model.campus)
        return Button { model.change(stop) } label: {
            Group {
                if let place, case .droppedPin = model.directions[stop] {
                    // Pins are all called the same, so this says which.
                    Text("\(Text(place.title).foregroundStyle(Color.primary))  \(Text(place.subtitle).font(.subheadline).foregroundStyle(Color.secondary))")
                } else if let place {
                    Text(place.title).foregroundStyle(Color.primary)
                } else {
                    Text(stop.prompt).foregroundStyle(Color.secondary)
                }
            }
            .lineLimit(1)
            .padding(.horizontal, 12)
            .frame(maxWidth: .infinity, minHeight: Self.fieldHeight, alignment: .leading)
            .background(Color(.systemBackground).opacity(0.6), in: .rect(cornerRadius: 12))
            .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(stop == .origin ? "Start" : "Destination")
        .accessibilityValue(place?.title ?? stop.prompt)
        .accessibilityIdentifier(stop == .origin ? "originField" : "destinationField")
    }
}
