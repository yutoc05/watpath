import CampusModel
import SwiftUI

/// Street ↔ Path switch. The camera doesn't move when it changes.
struct MapModePicker: View {
    @Binding var mode: AppModel.MapMode

    var body: some View {
        Picker("Map", selection: $mode) {
            Text("Street").tag(AppModel.MapMode.street)
            Text("Path").tag(AppModel.MapMode.path)
        }
        .pickerStyle(.segmented)
        .frame(width: 150)
        .padding(4)
        .glassEffect(.regular, in: .capsule)
        .accessibilityIdentifier("mapModePicker")
    }
}

/// The floors of the building in view, highest on top. Picking one cuts the building open there.
struct FloorPicker: View {
    /// Shorter than a button should be alone, but these are stacked, and MC has six.
    private static let rowHeight = 38.0

    let building: Building
    let floor: String
    let pick: (String) -> Void

    var body: some View {
        VStack(spacing: 2) {
            Text(building.code)
                .font(.caption2.weight(.heavy))
                .foregroundStyle(.secondary)
                .padding(.top, 10)
                .accessibilityHidden(true)
            ForEach(building.drawnFloors.reversed(), id: \.name) { choice in
                Button { pick(choice.name) } label: {
                    Text(choice.name)
                        .font(.body.weight(.semibold).monospacedDigit())
                        .foregroundStyle(choice.name == floor ? AnyShapeStyle(building.swatch.ink) : AnyShapeStyle(.primary))
                        .frame(width: Self.rowHeight, height: Self.rowHeight)
                        .background(choice.name == floor ? AnyShapeStyle(building.swatch.fill) : AnyShapeStyle(.clear), in: .circle)
                        .contentShape(.rect)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("\(building.code), \(choice.title)")
                .accessibilityAddTraits(choice.name == floor ? .isSelected : [])
                .accessibilityIdentifier("floor-\(choice.name)")
            }
        }
        .padding(.horizontal, 4)
        .padding(.bottom, 4)
        .glassEffect(.regular, in: .capsule)
        .sensoryFeedback(.selection, trigger: floor)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("floorPicker")
    }
}
