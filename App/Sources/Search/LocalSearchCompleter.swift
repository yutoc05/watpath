import CampusGeo
import MapKit
import Observation

/// Apple's search for places outside our campus data (addresses, shops, transit), in the city
/// around campus. Anywhere further is no use to a map of where to walk.
@Observable
final class LocalSearchCompleter: NSObject, MKLocalSearchCompleterDelegate {
    private(set) var results: [MKLocalSearchCompletion] = []
    /// Whether an answer is still on its way.
    private(set) var isSearching = false

    @ObservationIgnored private let completer = MKLocalSearchCompleter()
    @ObservationIgnored private let region: MKCoordinateRegion

    init(around center: GeoCoordinate) {
        region = MKCoordinateRegion(center: center.clCoordinate, latitudinalMeters: 15_000, longitudinalMeters: 15_000)
        super.init()
        completer.delegate = self
        completer.region = region
        completer.regionPriority = .required
        completer.resultTypes = [.address, .pointOfInterest]
    }

    func update(query: String) {
        let trimmed = query.trimmingCharacters(in: .whitespaces)
        guard trimmed.count >= 2 else {
            completer.cancel()
            results = []
            isSearching = false
            return
        }
        // Asking the same thing again gets no answer.
        isSearching = isSearching || trimmed != completer.queryFragment
        completer.queryFragment = trimmed
    }

    /// Looks up the coordinate behind a completion.
    func resolve(_ completion: MKLocalSearchCompletion) async -> MapItemPlace? {
        let request = MKLocalSearch.Request(completion: completion)
        request.region = region
        request.regionPriority = .required
        guard let item = try? await MKLocalSearch(request: request).start().mapItems.first else { return nil }
        return MapItemPlace(item)
    }

    func completerDidUpdateResults(_ completer: MKLocalSearchCompleter) {
        results = completer.results
        isSearching = false
    }

    func completer(_ completer: MKLocalSearchCompleter, didFailWithError error: any Error) {
        results = []
        isSearching = false
    }
}
