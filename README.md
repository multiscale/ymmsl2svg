# ymmsl2svg: Visualize yMMSL workflows

Visualize yMMSL workflow as Scalable Vector Graphics (SVG).

This tool takes a yMMSL model (from a v0.2 yMMSL file) and generates an SVG image to
represent it.

## Examples

Click to open the image in a new tab and enable interactive features, such as tooltips
with the port name when hovering over a port.

**Dispatch coupling with model ports**: `first` runs before `second`. F_INIT ports
(open diamonds) are on the left and O_F ports (closed diamonds) on the right. The
model's own ports are on its edges: its F_INIT ports feed `first`, and its O_F port
receives the output of `second`.

[![Dispatch coupling with model ports](examples/simple-dispatch.svg)](https://raw.githubusercontent.com/multiscale/ymmsl2svg/refs/heads/main/examples/simple-dispatch.svg)

**Call/release coupling**: `macro` sends from its O_I ports (closed circles) to
`micro1` and `micro2`, which are dispatch coupled, and receives their results on its S
ports (open circles).

[![Call/release coupling](examples/macro-micro-dispatched.svg)](https://raw.githubusercontent.com/multiscale/ymmsl2svg/refs/heads/main/examples/macro-micro-dispatched.svg)

**Several and nested subtimelines**: `macro` calls `micro_a` and `meso_b` in two
separate subtimelines, and `meso_b` has two subtimelines of its own. The conduits from
`source` and to `sink` have filters: they are drawn like any other conduit, between
the timelines that the filters connect.

[![Several and nested subtimelines](examples/three-subtimelines-with-filters.svg)](https://raw.githubusercontent.com/multiscale/ymmsl2svg/refs/heads/main/examples/three-subtimelines-with-filters.svg)

**Interact coupling**: `bridge` is interact coupled with `A` and with `B`. Components
with matching timelines are placed next to each other, with the conduits between them
below.

[![Interact coupling](examples/timescale-bridge.svg)](https://raw.githubusercontent.com/multiscale/ymmsl2svg/refs/heads/main/examples/timescale-bridge.svg)

## Installation

`ymmsl2svg` is [available on PyPI](https://pypi.org/project/ymmsl2svg/) and can be
installed with pip:

```bash
pip install ymmsl2svg
```

## Usage

### Command line

```bash
# Create 'workflow.svg' from the root model in 'workflow.ymmsl'
ymmsl2svg workflow.ymmsl -o workflow.svg

# Show all options and settings
ymmsl2svg --help
```

The settings change the layout, for example
`ymmsl2svg workflow.ymmsl -o workflow.svg --collapse-conduits --component-width 150`:

| Setting | Default | Description |
| --- | --- | --- |
| `--collapse-conduits` | off | Draw one conduit per pair of connected components, instead of one per pair of ports. |
| `--no-resequence-ports` | reorder | Keep the port order of the yMMSL file, instead of reordering ports to reduce crossing conduits. |
| `--component-width` | 100 | Minimum width of a component. |
| `--component-height` | 50 | Minimum height of a component. |
| `--component-border` | 2 | Border width of a component. |
| `--model-border` | 2 | Border width of the model. |
| `--text-margin` | 5 | Approximate margin around the component name. |
| `--port-size` | 7 | Space for a port; changes the spacing, not the size of the port symbols. |
| `--port-margin` | 10 | Distance between the centers of two ports. |
| `--port-group-gap` | 14 | Minimum horizontal distance between groups of O_I and S ports. |
| `--subtimeline-gap` | 7 | Horizontal distance between the subtimelines of a component. |
| `--lane-margin` | 8 | Distance between conduits that run side by side; must be at least `--port-size` and more than `--conduit-width`. |
| `--conduit-width` | 2 | Line width of a conduit. |

The defaults of `--port-group-gap` and `--subtimeline-gap` do not follow `--port-size`:
set them as well if you change it.

### Live viewer

`ymmsl2svg-live` shows the diagram of a yMMSL file in your browser and re-renders it
every time you save the file, so you can edit yMMSL in your favourite text editor with
a live preview next to it. If you save a file with errors, the error message appears
above the last working diagram. If there is no working diagram yet, you see just the
error until you fix it. It works on Linux, macOS and Windows (including WSL).

To use it on your own computer, run:

```bash
ymmsl2svg-live workflow.ymmsl
```

This opens the viewer in your browser. If no browser opens (for example on WSL), copy
the address printed in the terminal, `http://127.0.0.1:8765`, into your browser. Use
`--no-open-browser` if you don't want a browser to open automatically. If that address
is already in use, choose another number with `--port`, for example `--port 12345`.

`ymmsl2svg-live` takes the same settings as `ymmsl2svg`; run `ymmsl2svg-live --help` for
all options.

### Python

```python
from pathlib import Path
from ymmsl2svg import ymmsl2svg
from ymmsl2svg.settings import settings

settings.collapse_conduits = True  # Optional: change settings before drawing
Path("workflow.svg").write_text(str(ymmsl2svg(Path("workflow.ymmsl"))))
```

`ymmsl2svg` also accepts the yMMSL text itself as a string, instead of a `Path`.

## Not supported

No SVG is generated (an error is raised) for:

- a component with matching timelines with more than two other components:
  components with matching timelines are drawn side by side in a row, so each can have
  at most two such partners;
- an F_INIT conduit between two components in the same row of components with
  matching timelines;
- F_INIT conduits that form a cycle between groups of components with matching
  timelines.

The SVG is generated, but incomplete, for:

- O_I and S ports of the model: they are not drawn, and their conduits may be missing
  or wrong (a warning is logged);
- filters: conduits with filters are drawn as normal conduits.

Furthermore, only the root model of a single yMMSL file is drawn.

## Legal

Copyright 2026 ITER Organization. The code in this repository is licensed under the
[Apache-2.0 license](LICENSE.txt)
