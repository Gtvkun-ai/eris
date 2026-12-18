# Focus Desk physics dependencies

The bridge estimates demand at each joint using a simply supported beam influence line. A crate of weight W at normalized position a contributes 4W min(a,u) (1 − max(a,u)) at joint position u. Only contacts reaching the deck count. The normal capacity is 5.2 game units. Reinforcement adds up to 3.8 near the splice. A joint accumulates damage above capacity and recovers three times as fast below capacity. Full damage takes 180 ticks at 120 Hz.

The demolition scene adapts the [Matter.js wrecking ball example](https://github.com/liabru/matter-js/blob/8a67787735585f02c4b46eabf7b9fcc1c7c321da/examples/wreckingBall.js) under the same MIT license. The ball swings on a fixed length constraint. A brick counts as displaced if its centre moves over 32 world units from its starting point.

Local browser bundles copied from MIT-licensed upstream releases. No npm install or CDN is needed.

| Upstream | Commit | Bundle from build/ | License |
| --- | --- | --- | --- |
| [Matter.js 0.20.0](https://github.com/liabru/matter-js/tree/8a67787735585f02c4b46eabf7b9fcc1c7c321da) | 8a67787735585f02c4b46eabf7b9fcc1c7c321da | matter.min.js | [MIT](matter.LICENSE.txt) |
| [matter-attractors 0.1.6](https://github.com/liabru/matter-attractors/tree/72b155b09602fbc51a23257cc7d22891cf8b676a) | 72b155b09602fbc51a23257cc7d22891cf8b676a | matter-attractors.min.js | [MIT](matter-attractors.LICENSE.txt) |

The plugin targets Matter.js 0.12. The orbit scene calls its Engine.update hook directly before each Matter step and supplies an attractor on the central body, so other scenes have no global engine hooks. Run the browser integration test when upgrading either dependency.

The bridge scene adapts the [Matter.js bridge example](https://github.com/liabru/matter-js/blob/8a67787735585f02c4b46eabf7b9fcc1c7c321da/examples/bridge.js) under the same MIT license. It uses a segmented deck and two fixed anchors. Sag is the maximum downward displacement of a segment centre divided by the anchor span. The water line removes fallen crates. This is a qualitative classroom model.
