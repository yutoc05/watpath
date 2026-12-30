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
/// It takes the room it's given, and scrolls if that's less than its floors need.
struct FloorPicker: View {
    /// Shorter than a button should be alone, but these are stacked, and Dana Porter has ten.
    private static let rowHeight = 38.0, rowSpacing = 2.0

    let building: Building
    let floor: String
    let pick: (String) -> Void

    var body: some View {
        let floors = Array(building.drawnFloors.reversed())
        VStack(spacing: Self.rowSpacing) {
            Text(building.code)
                .font(.caption2.weight(.heavy))
                .foregroundStyle(.secondary)
                .padding(.top, 10)
                .accessibilityHidden(true)
            ScrollViewReader { list in
                ScrollView(showsIndicators: false) {
                    VStack(spacing: Self.rowSpacing) {
                        ForEach(floors, id: \.name) { row($0) }
                    }
                }
                .scrollBounceBehavior(.basedOnSize)
                .frame(width: Self.rowHeight)
                .frame(maxHeight: Double(floors.count) * (Self.rowHeight + Self.rowSpacing) - Self.rowSpacing)
                // Whatever changes how much of it shows, the floor on the map is in sight.
                .onGeometryChange(for: Double.self) { $0.size.height } action: { _ in list.scrollTo(floor, anchor: .center) }
                .onChange(of: floor) { withAnimation(.snappy) { list.scrollTo(floor, anchor: .center) } }
            }
        }
        .padding(.horizontal, 4)
        .padding(.bottom, 4)
        .clipShape(.capsule)
        .glassEffect(.regular, in: .capsule)
        .sensoryFeedback(.selection, trigger: floor)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("floorPicker")
    }

    private func row(_ choice: Floor) -> some View {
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
