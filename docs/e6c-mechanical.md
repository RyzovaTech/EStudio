# E6C — native mechanical manufacturing candidates

Actual vendored FreeCAD creates two FCStd rectangular solid fixtures. Reopen the approved FCStd, export STEP via Part and STL via MeshPart, reopen STEP and measure the single native solid. Independently validate STL finite coordinates, outward facet winding, closed oriented edges, Euler characteristic, bounds and signed volume against the requested rectangular dimensions. Bind raw native exports and geometry evidence to exact source revision and SHA-256, with explicit approval and stale/no-overwrite export gates. Four synthetic mesh contract tests; actual native CI separate. Only FreeCAD rebuild with existing exact cache keys.

Bounded single rectangular solid at origin only, millimetres assumed for STL. Not general curved CAD or enclosure qualification, material/tolerance selection, toolpaths, print slicing, physical production or manufacturing clearance. Trusted local native runtime; no hostile document sandbox. Native CI pending.
