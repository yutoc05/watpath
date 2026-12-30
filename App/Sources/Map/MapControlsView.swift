import CoreLocation
import MapKit
import UIKit

/// Apple Maps-style controls (locate me, 2D/3D, compass) floating over the map.
final class MapControlsView: UIView, CLLocationManagerDelegate {
    private let mapView: MKMapView
    private let trackingButton: MKUserTrackingButton
    /// Takes the tracking button's place when the app isn't allowed the location. Apple's would
    /// spin for good.
    private let locationOffButton = UIButton(type: .system)
    private let locationManager = CLLocationManager()
    private let pitchButton = UIButton(type: .system)
    private let compassButton: MKCompassButton
    private let buttonBackground = UIVisualEffectView(effect: UIGlassEffect())

    init(mapView: MKMapView) {
        self.mapView = mapView
        trackingButton = MKUserTrackingButton(mapView: mapView)
        compassButton = MKCompassButton(mapView: mapView)
        super.init(frame: .zero)

        mapView.showsCompass = false
        mapView.showsUserTrackingButton = false
        mapView.pitchButtonVisibility = .hidden

        compassButton.compassVisibility = .adaptive
        pitchButton.titleLabel?.font = .systemFont(ofSize: 15, weight: .semibold)
        pitchButton.accessibilityHint = "Switches between a flat map and a tilted 3D view"
        pitchButton.addTarget(self, action: #selector(togglePitch), for: .touchUpInside)
        updatePitchButton()
        locationOffButton.setImage(UIImage(systemName: "location.slash", withConfiguration: UIImage.SymbolConfiguration(pointSize: 17)), for: .normal)
        locationOffButton.accessibilityLabel = "Location is off"
        locationOffButton.addTarget(self, action: #selector(offerSettings), for: .touchUpInside)
        locationOffButton.isHidden = true
        locationManager.delegate = self  // which reports where things stand now, too

        // Gold can't be read on glass over a bright map, which this is in dark mode too.
        tintColor = .label
        let stack = UIStackView(arrangedSubviews: [trackingButton, locationOffButton, pitchButton])
        stack.axis = .vertical
        buttonBackground.layer.cornerRadius = 22
        buttonBackground.clipsToBounds = true
        buttonBackground.contentView.addSubview(stack)
        addSubview(buttonBackground)
        addSubview(compassButton)

        for view in [stack, buttonBackground, compassButton] as [UIView] {
            view.translatesAutoresizingMaskIntoConstraints = false
        }
        NSLayoutConstraint.activate([
            stack.topAnchor.constraint(equalTo: buttonBackground.contentView.topAnchor),
            stack.bottomAnchor.constraint(equalTo: buttonBackground.contentView.bottomAnchor),
            stack.leadingAnchor.constraint(equalTo: buttonBackground.contentView.leadingAnchor),
            stack.trailingAnchor.constraint(equalTo: buttonBackground.contentView.trailingAnchor),
            trackingButton.widthAnchor.constraint(equalToConstant: 44),
            trackingButton.heightAnchor.constraint(equalToConstant: 44),
            locationOffButton.heightAnchor.constraint(equalToConstant: 44),
            pitchButton.heightAnchor.constraint(equalToConstant: 44),
            buttonBackground.topAnchor.constraint(equalTo: topAnchor),
            buttonBackground.leadingAnchor.constraint(equalTo: leadingAnchor),
            buttonBackground.trailingAnchor.constraint(equalTo: trailingAnchor),
            compassButton.topAnchor.constraint(equalTo: buttonBackground.bottomAnchor, constant: 10),
            compassButton.centerXAnchor.constraint(equalTo: centerXAnchor),
            compassButton.bottomAnchor.constraint(equalTo: bottomAnchor),
        ])
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }

    /// Call when the camera changes so the 2D/3D button shows the right mode.
    func updatePitchButton() {
        // Like Apple Maps: the button names the mode you'd switch to.
        pitchButton.setTitle(mapView.camera.pitch < 1 ? "3D" : "2D", for: .normal)
    }

    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        let isOff = [.denied, .restricted].contains(manager.authorizationStatus)
        trackingButton.isHidden = isOff
        locationOffButton.isHidden = !isOff
    }

    @objc private func offerSettings() {
        let alert = UIAlertController(
            title: "Location is off", message: "To see where you are on the map, let WatPath use your location in Settings.", preferredStyle: .alert
        )
        alert.addAction(UIAlertAction(title: "Not Now", style: .cancel))
        alert.addAction(UIAlertAction(title: "Open Settings", style: .default) { _ in
            if let url = URL(string: UIApplication.openSettingsURLString) { UIApplication.shared.open(url) }
        })
        // Over the card, if there is one.
        var presenter = window?.rootViewController
        while let next = presenter?.presentedViewController { presenter = next }
        presenter?.present(alert, animated: true)
    }

    @objc private func togglePitch() {
        guard let camera = mapView.camera.copy() as? MKMapCamera else { return }
        camera.pitch = mapView.camera.pitch < 1 ? CampusMapController.tilt : 0
        mapView.setCamera(camera, animated: true)
    }
}
