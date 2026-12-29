import UIKit

/// Hears fingers come down, from the first until the last one lifts, and gets in nothing's way.
final class TouchDownRecognizer: UIGestureRecognizer {
    private var fingers: Set<UITouch> = []

    var isTouched: Bool { !fingers.isEmpty }

    override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent) {
        fingers.formUnion(touches)
        state = state == .possible ? .began : .changed
    }

    override func touchesEnded(_ touches: Set<UITouch>, with event: UIEvent) {
        fingers.subtract(touches)
        state = fingers.isEmpty ? .ended : .changed
    }

    override func touchesCancelled(_ touches: Set<UITouch>, with event: UIEvent) {
        fingers.subtract(touches)
        state = fingers.isEmpty ? .cancelled : .changed
    }

    override func reset() {
        super.reset()
        fingers = []
    }

    override func canBePrevented(by preventingGestureRecognizer: UIGestureRecognizer) -> Bool { false }
    override func canPrevent(_ preventedGestureRecognizer: UIGestureRecognizer) -> Bool { false }
}

/// A double tap whose second tap has to come soon. A single tap waits to see that it isn't the
/// first of two, and the time UIKit allows for that is long enough to feel slow.
final class QuickDoubleTapRecognizer: UITapGestureRecognizer {
    private static let secondTapSeconds = 0.2
    private var timeout: Task<Void, Never>?

    override init(target: Any?, action: Selector?) {
        super.init(target: target, action: action)
        numberOfTapsRequired = 2
    }

    override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent) {
        timeout?.cancel()
        super.touchesBegan(touches, with: event)
    }

    override func touchesEnded(_ touches: Set<UITouch>, with event: UIEvent) {
        super.touchesEnded(touches, with: event)
        guard state == .possible else { return }
        timeout = Task { [weak self] in
            try? await Task.sleep(for: .seconds(Self.secondTapSeconds))
            guard !Task.isCancelled, let self, state == .possible else { return }
            state = .failed
        }
    }

    override func reset() {
        super.reset()
        timeout?.cancel()
    }
}
