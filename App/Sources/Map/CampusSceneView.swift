import CampusGeo
import CampusScene
import QuartzCore
import UIKit

/// The 3D campus, drawn with Metal between the street map and everything placed on top.
/// Clear outside campus, so Apple's map shows around it. It never takes touches.
final class CampusSceneView: UIView {
    override class var layerClass: AnyClass { CAMetalLayer.self }

    private var renderer: SceneRenderer?
    private var drawn: (frame: SceneRenderer.Frame, size: CGSize)?

    init() {
        super.init(frame: .zero)
        isUserInteractionEnabled = false
        isOpaque = false
        alpha = 0
        guard let metal = layer as? CAMetalLayer else { return }
        metal.pixelFormat = .bgra8Unorm_srgb
        metal.isOpaque = false
        // Frames join the same transaction as the labels and routes over them, so nothing
        // trails anything else.
        metal.presentsWithTransaction = true
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) is not used") }

    func show(_ renderer: SceneRenderer) {
        self.renderer = renderer
        (layer as? CAMetalLayer)?.device = renderer.device
        drawn = nil
    }

    /// Draws a frame, unless it would be the one already on screen.
    func update(_ frame: SceneRenderer.Frame) {
        guard let renderer, let metal = layer as? CAMetalLayer, bounds.width > 0 else { return }
        let scale = window?.screen.scale ?? traitCollection.displayScale
        let size = CGSize(width: bounds.width * scale, height: bounds.height * scale)
        if let drawn, drawn == (frame, size) { return }
        metal.contentsScale = scale
        metal.drawableSize = size
        guard let drawable = metal.nextDrawable() else { return }
        let work = renderer.draw(frame, into: drawable.texture)
        work?.waitUntilScheduled()
        drawable.present()
        drawn = (frame, size)
    }
}
