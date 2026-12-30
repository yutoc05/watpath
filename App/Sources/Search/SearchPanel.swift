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
    /// The place of Apple's being looked up, which takes a moment.
    @State private var opening: MKLocalSearchCompletion?
    @State private var lookup: Task<Void, Never>?
    @State private var couldNotOpen: String?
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
        .onDisappear { stopOpening() }
        .onChange(of: query) {
            stopOpening()
            completer.update(query: query)
        }
        .alert("Couldn't open \(couldNotOpen ?? "that place")", isPresented: Binding(get: { couldNotOpen != nil }, set: { if !$0 { couldNotOpen = nil } })) {
            Button("OK") {}
        } message: {
            Text("Places off campus come from Apple Maps. Check your connection and try again.")
        }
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
                        subtitle: model.locationProblem ?? "",
                        systemImage: "location.fill"
                    )
                }
                .disabled(model.locationProblem != nil)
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
            Section {
                ForEach(model.campus.popular, id: \.self) { reference in
                    placeButton(.campus(reference))
                }
            } header: {
                Text("Popular Locations")
            } footer: {
                about.frame(maxWidth: .infinity).padding(.top, 12)
            }
        }
    }

    private var about: some View {
        VStack(spacing: 2) {
            Text("Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)")
            if let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String {
                Text("WatPath \(version)")
            }
        }
        .font(.caption)
        .foregroundStyle(.secondary)
        .tint(.secondary)
        .multilineTextAlignment(.center)
    }

    @ViewBuilder
    private var resultSections: some View {
        let campusResults = model.searchIndex.search(query)
        if !campusResults.isEmpty {
            Section("On Campus") {
                ForEach(campusResults, id: \.place) { result in
                    placeButton(.campus(result.place), subtitle: result.subtitle)
                }
            }
        }
        if !completer.results.isEmpty {
            Section("Other Places") {
                ForEach(completer.results, id: \.self) { completion in
                    Button { open(completion) } label: {
                        HStack {
                            PlaceRow(title: completion.title, subtitle: completion.subtitle, systemImage: "mappin")
                            if completion == opening {
                                Spacer()
                                ProgressView()
                            }
                        }
                    }
                }
            }
        }
        if campusResults.isEmpty && completer.results.isEmpty && !completer.isSearching {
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

    /// Looks up a place of Apple's and chooses it, unless something else happens first.
    private func open(_ completion: MKLocalSearchCompletion) {
        stopOpening()
        UIApplication.shared.dismissKeyboard()
        opening = completion
        lookup = Task {
            let item = await completer.resolve(completion)
            guard !Task.isCancelled, model.activity == .searching else { return }
            opening = nil
            if let item {
                choose(.mapItem(item))
            } else {
                couldNotOpen = completion.title
            }
        }
    }

    private func stopOpening() {
        lookup?.cancel()
        opening = nil
    }

    /// `subtitle` is for a result that has more to say than the place's own.
    private func placeButton(_ place: Place, subtitle: String? = nil) -> some View {
        Button {
            choose(place)
        } label: {
            if let summary = place.summary(in: model.campus) {
                PlaceRow(title: summary.title, subtitle: subtitle ?? summary.subtitle, systemImage: summary.systemImage, swatch: summary.swatch)
            }
        }
    }

    private func selectTopResult() {
        if let top = model.searchIndex.search(query, limit: 1).first {
            choose(.campus(top.place))
        } else if let first = completer.results.first {
            open(first)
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
