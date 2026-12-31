# ADR-003: Every floor is its own part of the graph

*Status: Accepted · 2026-11-06 · Floors reworked 2026-12-23*

## Context

Buildings here are joined at different floors. The bridge from MC reaches QNC on floor 2, and the one from E3 leaves on floor 4. A route through E3 from one to the other climbs stairs, and has to say so.

Routes also have to trade time against time outside. Someone choosing between walking across the quad and going through three buildings wants to see both, with honest numbers, and offline.

## Decision

### One graph, built ahead of time

`tools/compiler/graph.py` builds one walking graph, and ships it as `graph.json`:

- **Indoors:** the Path Map's own lines, on the floor each belongs to, so a route can only go where the map shows a hall. Two lines meet only where they share a vertex and a floor.
- **Between floors:** stairs, bridges, tunnels, and links where a hall runs on into the next building.
- **Outdoors:** OSM footpaths. Ring Road and bigger roads are left out, because their sidewalks and crossings are mapped separately.
- **Doors:** the join. Indoors, the way from the nearest walking line goes around corners, over floor that the Path Map shows open (`way_in` in `open_floor.py`). Where the plan leaves out a vestibule, a way is cut square to the walls, through at most 9 m of them. If it's further, only rooms lead to that door, and it has no way in. Outdoors, a straight stub reaches the nearest footpath, as long as it doesn't cross a building.

Exits and stairwell doors have a one-way stub, because they may be locked from outside. You can still walk up to one: it just doesn't let you in. One that's far from every hall on its floor has no stub indoors at all. It leaves from rooms the map doesn't show, and a line to it would cut through their walls.

### Floors are places, not a tally

At first the map had one level. The graph did too, and the search ran over (node, floor), charging for stairs nobody could see. Now that every floor is drawn, every floor has its own nodes, with their heights. A stair is an edge like any other, and costs 15 s a storey. The search is plain Dijkstra, and a route knows where it climbs as well as how far.

A two-storey bridge is two edges, one for each floor it joins. A link has no length: it only carries the change of numbering (DC's floor 2 is E3's floor 3).

### Without the floor plans

Where the stairs are comes from [UW's floor plans](005-3d-campus.md). A building without one has one known set of corridors. So every floor that a connection reaches gets a copy of it, with stairs between the copies right where the connection comes in. That charges for the climb without claiming to know where it happens.

A door opens on the floor nearest the ground, or on every copy where only one floor is known. Door levels from OSM are ignored until a door is surveyed, because OSM counts from 0 and no sign on campus does.

### Several routes from one idea: how much is outside worth?

The planner runs the search with `cost = t_inside + λ·t_outside` for λ from 1 to 50, then keeps what's worth choosing between:

1. Drop anything taking more than 1.6× as long as the fastest (or two minutes longer, on short walks). PAC to HH has a 95% indoor route, at 15 minutes against 8.
2. Drop anything beaten on both time and meters outside (the Pareto front).
3. Keep the fastest and the most indoor. Add others only if they share less than 80% of their length with what's kept, or spare at least 30 m outside.

One λ-sweep finds only points on the convex hull of that front, so some trade-offs in between are missed. That's acceptable: the ones that matter are the ends.

When nothing is traded for anything, there's one route, labelled "Best route". The plan's "2–4 routes" is a limit, not a quota: offering a worse route to fill out a list isn't a choice.

### Pins don't change the graph

A pin joins the nearest edge through temporary attachments to that edge's two ends, so one graph serves any number of searches without being copied or locked. Two pins on one edge get a direct walk, since neither would otherwise reach a node.

## Measured

On an iPhone 12, off the main thread, on the whole graph (6,227 nodes and 8,004 edges). The Release times for route lists cover three passes over every pair of the 64 places, both ways, and the Debug ones a single pass:

| Step | Release | Debug |
|---|---|---|
| Load the graph | 39 ms | 43 ms |
| Prepare the router | 3 ms | 15 ms |
| Find a route list, mean of all 4,032 pairs | 3.5 ms | 42 ms |
| Find a route list, 95th percentile | 6.6 ms | 80 ms |
| Find a route list, slowest pair | 7.8 ms | 94 ms |

## Consequences

- **Times are estimates.** A stair takes the same time however it's built, and nobody waits for an elevator.
- **A route never goes through a wall that's drawn.** At first, stubs to doors did, for up to 15 m, and it looked broken. Now the compiler opens the way it sends people, or doesn't send them, and stops at a line that runs through something solid. The price is a few side doors, 34 of 314, that lead nowhere on the map.
- **Buildings with no lines** (CIF, DP, ERC, LHI, M3, OPT, PAC and PAS, without [the floor plans](005-3d-campus.md)) can be reached but not crossed: routes end at their doors. Giving them lines later is a data change.
- **ESC–EIT tunnel:** it has no line, so routes can't use it until it's mapped.
- **Nothing is known about hours, locks or accessibility.** A route may use a door that's locked at night, or stairs someone can't climb.
