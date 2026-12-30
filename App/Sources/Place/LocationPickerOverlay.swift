import SwiftUI

/// "Choose on map": a pin fixed where the map keeps its center. The map moves; the pin doesn't.
/// In the Street Map it can go anywhere. In the Path Map it finds somewhere to walk.
struct LocationPickerOverlay: View {
    /// How far up the button reaches, with a little room above it.
    static let buttonClearance = 96.0

    let model: AppModel
    private let pinHeight = 44.0

    var body: some View {
        ZStack {
            if let anchor = model.mapAnchor {
                pin
                    // Put the pin's tip, not its middle, on the anchor point.
                    .position(x: anchor.x, y: anchor.y - pinHeight / 2)
                    .ignoresSafeArea()
                    .allowsHitTesting(false)
            }
            VStack {
                Spacer()
                Button { model.finishPickingLocation() } label: {
                    Text("Set Location").frame(maxWidth: .infinity)
                }
                .mainButton()
                .controlSize(.large)
                .disabled(model.pickerCoordinate == nil)
                .padding(.horizontal, 16)
                .padding(.bottom, 32)  // above Apple's logo and legal link
            }
        }
    }

    private var pin: some View {
        Image(systemName: "mappin")
            .font(.system(size: 40, weight: .semibold))
            .foregroundStyle(.red)
            .shadow(radius: 3, y: 2)
            .frame(height: pinHeight, alignment: .bottom)
            .background(alignment: .bottom) {
                Ellipse().fill(.black.opacity(0.25)).frame(width: 12, height: 5).offset(y: 2)
            }
    }
}

/// The bar at the top while picking a location: what it's for, and the live coordinate.
struct LocationPickerBar: View {
    let model: AppModel
    /// The stop the pin is for, or nil for a place to look at.
    let stop: AppModel.Stop?

    var body: some View {
        HStack(spacing: 4) {
            Button("Back", systemImage: "chevron.left") { model.cancelPickingLocation() }
                .labelStyle(.iconOnly)
                .fontWeight(.semibold)
                .foregroundStyle(.primary)
                .frame(width: 40, height: 44)
                .contentShape(.rect)
            VStack(alignment: .leading, spacing: 2) {
                Text(stop?.prompt ?? "Choose on map")
                    .font(.headline)
                    .accessibilityIdentifier("pickerTitle")
                Text(model.pickerCoordinate?.formatted ?? " ")
                    .accessibilityIdentifier("pickerCoordinate")
                    .font(.subheadline.monospacedDigit())
                    .foregroundStyle(.secondary)
                    .contentTransition(.numericText())
            }
            Spacer()
        }
        .padding(.vertical, 8)
        .padding(.horizontal, 4)
        .glassEffect(.regular, in: .rect(cornerRadius: 26))
    }
}
