/// One step of a walk: an edge, and which way along it.
struct Hop: Sendable {
    var edge: Int
    var isForward: Bool
}

/// The cheapest walk between two endpoints.
struct Walk: Sendable {
    /// Index into the start's attachments. Nil when the walk stays on one edge.
    var startAttachment: Int?
    var hops: [Hop]
    var endAttachment: Int?
}

/// Dijkstra over the graph's nodes. Every node indoors is on a known floor, and the only way
/// to another is a stair, so what changing floors costs is on the stairs themselves.
struct PathSearch {
    let graph: WalkGraph
    let model: TimeModel

    private struct Back {
        /// The node before this one, or -1 at the start.
        var node: Int32 = -1
        /// The edge taken, or the attachment when `node` is -1.
        var via: Int32 = -1
        var isForward = true
    }

    /// The cheapest walk, where a second outside costs `outsideWeight` seconds inside.
    /// `direct` is the walk between the two endpoints when they're on the same edge.
    func cheapestWalk(from start: Endpoint, to end: Endpoint, direct: Endpoint.Attachment?, outsideWeight: Double) -> Walk? {
        var best = [Double](repeating: .infinity, count: graph.nodes.count)
        var back = [Back](repeating: Back(), count: graph.nodes.count)
        var heap = MinHeap()

        func cost(of attachment: Endpoint.Attachment) -> Double {
            (attachment.inside + attachment.outside * outsideWeight) / model.walkingSpeed
        }

        for (index, attachment) in start.attachments.enumerated() {
            let total = cost(of: attachment)
            if total < best[attachment.node] {
                best[attachment.node] = total
                back[attachment.node] = Back(node: -1, via: Int32(index))
                heap.push(total, attachment.node)
            }
        }

        var arrival = direct.map(cost) ?? .infinity
        var arrivalNode = -1
        var arrivalAttachment = -1
        var attachmentsAt: [Int: [Int]] = [:]
        for (index, attachment) in end.attachments.enumerated() {
            attachmentsAt[attachment.node, default: []].append(index)
        }

        while let (total, node) = heap.pop() {
            guard total <= best[node] else { continue }
            guard total < arrival else { break }

            for index in attachmentsAt[node] ?? [] {
                let finish = total + cost(of: end.attachments[index])
                if finish < arrival {
                    arrival = finish
                    arrivalNode = node
                    arrivalAttachment = index
                }
            }

            for step in graph.steps[node] {
                let edge = graph.edges[step.edge]
                let next = total + model.seconds(along: edge) * (edge.kind.isInside ? 1 : outsideWeight)
                guard next < best[step.to] else { continue }
                best[step.to] = next
                back[step.to] = Back(node: Int32(node), via: Int32(step.edge), isForward: step.isForward)
                heap.push(next, step.to)
            }
        }

        guard arrival < .infinity else { return nil }
        guard arrivalNode >= 0 else { return Walk(startAttachment: nil, hops: [], endAttachment: nil) }

        var hops: [Hop] = []
        var node = arrivalNode
        while back[node].node >= 0 {
            hops.append(Hop(edge: Int(back[node].via), isForward: back[node].isForward))
            node = Int(back[node].node)
        }
        return Walk(startAttachment: Int(back[node].via), hops: hops.reversed(), endAttachment: arrivalAttachment)
    }
}

/// A binary min-heap of (cost, node).
private struct MinHeap {
    private var items: [(cost: Double, node: Int)] = []

    mutating func push(_ cost: Double, _ node: Int) {
        items.append((cost, node))
        var child = items.count - 1
        while child > 0 {
            let parent = (child - 1) / 2
            guard items[child].cost < items[parent].cost else { break }
            items.swapAt(child, parent)
            child = parent
        }
    }

    mutating func pop() -> (Double, Int)? {
        guard let first = items.first else { return nil }
        let last = items.removeLast()
        if !items.isEmpty {
            items[0] = last
            var parent = 0
            while true {
                let left = 2 * parent + 1, right = left + 1
                var smallest = parent
                if left < items.count, items[left].cost < items[smallest].cost { smallest = left }
                if right < items.count, items[right].cost < items[smallest].cost { smallest = right }
                guard smallest != parent else { break }
                items.swapAt(parent, smallest)
                parent = smallest
            }
        }
        return (first.cost, first.node)
    }
}
