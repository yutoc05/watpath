import CampusGeo
import CampusModel
import MapKit
import SwiftUI

/// The top search field shown while browsing the map.
struct SearchField: View {
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Label("Search campus", systemImage: "magnifyingglass")
                .foregroundStyle(.secondary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 16)
                .frame(height: 50)
                .contentShape(.capsule)
        }
        .buttonStyle(.plain)
        .glassEffect(.regular.interactive(), in: .capsule)
        .accessibilityLabel("Search")
    }
}

/// Full-screen search: Recent and Popular when empty, then campus results
/// (our own index) followed by Apple's results for everything else. It finds a place to
/// look at or, for directions, one of the two stops.
struct SearchPanel: View {
    let model: AppModel
    /// The stop to find, or nil for a place to look at. It's handed over rather than read from
    /// the model, so the panel stays as it was while it slides away.
    let stop: AppModel.Stop?
    @State private var query = ""
    @State private var completer: LocalSearchCompleter
    @FocusState private var isFieldFocused: Bool

    init(model: AppModel, stop: AppModel.Stop?) {
        self.model = model
        self.stop = stop
        _completer = State(initialValue: LocalSearchCompleter(around: model.campus.origin))
    }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 12) {
                HStack {
                    if stop == nil {
                        Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
                    } else {
                        Button("Back", systemImage: "chevron.left") { model.endSearch() }
                            .labelStyle(.iconOnly)
                            .fontWeight(.semibold)
                            .foregroundStyle(.primary)
                            .frame(width: 28, height: 44)
                            .contentShape(.rect)
                    }
                    TextField(stop?.prompt ?? "Search campus", text: $query)
                        .accessibilityIdentifier("searchText")
                        .focused($isFieldFocused)
                        .submitLabel(.search)
                        .autocorrectionDisabled()
                        .onSubmit(selectTopResult)
                    if !query.isEmpty {
                        Button("Clear", systemImage: "xmark.circle.fill") { query = "" }
                            .labelStyle(.iconOnly)
                            .foregroundStyle(.secondary)
                    }
                }
                .padding(.horizontal, 14)
                .frame(height: 44)
                .glassEffect(.regular, in: .capsule)

                if stop == nil {
                    Button("Cancel") { model.endSearch() }
                }
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 8)

            List {
                if query.trimmingCharacters(in: .whitespaces).isEmpty {
                    emptyQuerySections
                } else {
                    resultSections
                }
            }
            .listStyle(.insetGrouped)
            .scrollContentBackground(.hidden)
            .scrollDismissesKeyboard(.immediately)
        }
        .background(.regularMaterial)
        .onAppear { isFieldFocused = true }
        .onChange(of: query) { completer.update(query: query) }
    }

    /// Recent places, other than the two the directions are already between.
    private var recents: [Place] {
        model.recents.items.filter { stop == nil || ($0 != model.directions.origin && $0 != model.directions.destination) }
    }

    @ViewBuilder
    private var emptyQuerySections: some View {
        Section {
            if stop == .origin {
                Button {
                    if let here = model.currentLocation { model.setStop(.currentLocation(here)) }
                } label: {
                    PlaceRow(
                        title: "Your location",
                        subtitle: model.currentLocation == nil ? "Not available" : "",
                        systemImage: "location.fill"
                    )
                }
                .disabled(model.currentLocation == nil)
            }
            Button { model.beginPickingLocation() } label: {
                PlaceRow(title: "Choose on map", subtitle: "", systemImage: "mappin.and.ellipse")
            }
        }
        if !recents.isEmpty {
            Section {
                ForEach(recents, id: \.self) { place in
                    placeButton(place)
                }
            } header: {
                HStack {
                    Text("Recent")
                    Spacer()
                    Button("Clear") { model.clearRecents() }
                        .font(.subheadline)
                        .textCase(nil)
                }
            }
        }
        if stop == nil {
            Section("Popular Locations") {
                ForEach(model.campus.popular, id: \.self) { reference in
                    placeButton(.campus(reference))
                }
            }
        }
    }

    @ViewBuilder
    private var resultSections: some View {
        let campusResults = model.searchIndex.search(query)
        if !campusResults.isEmpty {
            Section("On Campus") {
                ForEach(campusResults, id: \.place) { result in
                    placeButton(.campus(result.place))
                }
            }
        }
        if !completer.results.isEmpty {
            Section("Other Places") {
                ForEach(completer.results, id: \.self) { completion in
                    Button {
                        // This can take a moment, and the screen doesn't change until it's done.
                        UIApplication.shared.dismissKeyboard()
                        Task {
                            if let item = await completer.resolve(completion) {
                                choose(.mapItem(item))
                            }
                        }
                    } label: {
                        PlaceRow(title: completion.title, subtitle: completion.subtitle, systemImage: "mappin")
                    }
                }
            }
        }
        if campusResults.isEmpty && completer.results.isEmpty {
            ContentUnavailableView.search(text: query)
                .listRowBackground(Color.clear)
        }
    }

    private func choose(_ place: Place) {
        if stop == nil {
            model.select(place, focus: true, remember: true)
        } else {
            model.setStop(place, remember: true)
        }
    }

    private func placeButton(_ place: Place) -> some View {
        Button {
            choose(place)
        } label: {
            if let summary = place.summary(in: model.campus) {
                PlaceRow(title: summary.title, subtitle: summary.subtitle, systemImage: summary.systemImage, swatch: summary.swatch)
            }
        }
    }

    private func selectTopResult() {
        if let top = model.searchIndex.search(query, limit: 1).first {
            choose(.campus(top.place))
        }
    }
}

struct PlaceRow: View {
    let title: String
    let subtitle: String
    let systemImage: String
    var swatch = Swatch.gold
    /// The disc grows with the text, as the symbol on it does.
    @ScaledMetric private var disc = 32
    @Environment(\.dynamicTypeSize) private var textSize

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: systemImage)
                .font(.body.weight(.semibold))
                .foregroundStyle(swatch.ink)
                .frame(width: disc, height: disc)
                .background(swatch.fill, in: .circle)
            // Color.primary rather than .primary: inside a List button, the hierarchical
            // styles resolve against the tint and the text would turn blue.
            VStack(alignment: .leading, spacing: 2) {
                Text(title).foregroundStyle(Color.primary)
                if !subtitle.isEmpty {
                    Text(subtitle).font(.subheadline).foregroundStyle(Color.secondary)
                }
            }
            .lineLimit(textSize.isAccessibilitySize ? 3 : 1)
        }
        .accessibilityElement(children: .combine)
    }
}

extension UIApplication {
    /// Drops the keyboard now, whatever has it up.
    func dismissKeyboard() {
        sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
    }
}
