# ymmsl2svg: Visualize yMMSL workflows

Visualize yMMSL workflow as Scalable Vector Graphics (SVG).

This tool takes a yMMSL model (from a v0.2 yMMSL file) and generates an SVG image to
represent it.

## Examples

Click to open the image in a new tab and enable interactive features, such as tooltips
with the port name when hovering over a port.

**Dispatch coupling with model ports:** `first` runs before `second`. F_INIT ports
(open diamonds) are on the left and O_F ports (closed diamonds) on the right. The
model's own ports are on its edges: its F_INIT ports feed `first`, and its O_F port
receives the output of `second`. See
[dispatch coupling](https://muscle3.readthedocs.io/en/latest/coupling.html#dispatch-coupling)
in the MUSCLE3 documentation.

[![Dispatch coupling with model ports](examples/simple-dispatch.svg)](https://raw.githubusercontent.com/multiscale/ymmsl2svg/refs/heads/main/examples/simple-dispatch.svg)

**Call/release coupling:** `macro` sends from its O_I ports (closed circles) to
`micro1` and `micro2`, which are dispatch coupled, and receives their results on its S
ports (open circles). See
[call/release coupling](https://muscle3.readthedocs.io/en/latest/coupling.html#call-release-coupling)
in the MUSCLE3 documentation.

[![Call/release coupling](examples/macro-micro-dispatched.svg)](https://raw.githubusercontent.com/multiscale/ymmsl2svg/refs/heads/main/examples/macro-micro-dispatched.svg)

**Several and nested subtimelines:** `macro` calls `micro_a` and `meso_b` in two
separate subtimelines, and `meso_b` has two subtimelines of its own. The conduits from
`source` and to `sink` have filters: they are drawn like any other conduit, between
the timelines that the filters connect. See
[timelines](https://ymmsl-python.readthedocs.io/en/latest/describing_models.html#timelines)
and
[conduit filters](https://ymmsl-python.readthedocs.io/en/latest/describing_models.html#conduit-filters)
in the yMMSL documentation.

[![Several and nested subtimelines](examples/three-subtimelines-with-filters.svg)](https://raw.githubusercontent.com/multiscale/ymmsl2svg/refs/heads/main/examples/three-subtimelines-with-filters.svg)

**Interact coupling:** `bridge` is interact coupled with `A` and with `B`. Components
with matching timelines are placed next to each other, with the conduits between them
below. See
[interact coupling](https://muscle3.readthedocs.io/en/latest/coupling.html#interact-coupling)
in the MUSCLE3 documentation and
[matching timelines](https://ymmsl-python.readthedocs.io/en/latest/describing_models.html#matching-timelines)
in the yMMSL documentation.

[![Interact coupling](examples/timescale-bridge.svg)](https://raw.githubusercontent.com/multiscale/ymmsl2svg/refs/heads/main/examples/timescale-bridge.svg)

**Note:** MUSCLE3's built-in `muscle_settings_in` port is only drawn if a conduit is
connected to it, and it is always the first F_INIT port of its component.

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
```

If the file contains more than one root model (a model that isn't used as the
implementation of a component), choose the one to draw with `-m/--model`, for example:

```bash
ymmsl2svg workflow.ymmsl -o workflow.svg --model my_model
```

The generated SVG can be customized by changing settings on the command line.
For example:

```bash
ymmsl2svg workflow.ymmsl -o workflow.svg --collapse-conduits --component-width 150
```

Use `ymmsl2svg --help` to list the available options and their descriptions.

### Live viewer

`ymmsl2svg-live` shows the diagram of a yMMSL file in your browser and re-renders it
every time you save the file, so you can edit yMMSL in your favourite text editor with
a live preview next to it. If you save a file with errors, the error message appears
above the last working diagram. If there is no working diagram yet, you see just the
error until you fix it.

To use it on your own computer, run:

```bash
ymmsl2svg-live workflow.ymmsl
```

This opens the viewer in your browser. If no browser opens (for example on WSL), copy
the address printed in the terminal, `http://127.0.0.1:8765`, into your browser. Use
`--no-open-browser` if you don't want a browser to open automatically. If that address
is already in use, choose another number with `--port`, for example `--port 12345`.

`ymmsl2svg-live` takes the same `-m/--model` option and drawing settings as
`ymmsl2svg`. Run `ymmsl2svg-live --help` for all options.

### Python API

You can also use `ymmsl2svg` directly from a Python script, see below example:

```python
from pathlib import Path
from ymmsl2svg import settings, ymmsl2svg

# Optional: change settings before drawing
settings.collapse_conduits = True

# The yMMSL file to draw
ymmsl_file = Path("workflow.ymmsl")

# Draw the root model of the yMMSL file
svg = ymmsl2svg(ymmsl_file)

# Convert the drawing to SVG text
svg_string = str(svg)

# Save the SVG text to a file
Path("workflow.svg").write_text(svg_string)
```

`ymmsl2svg` also accepts the yMMSL text itself as a string, instead of a `Path`. If you
have already loaded a yMMSL `Configuration`, use `configuration2svg` instead. Both
take an optional `model` argument, like the `--model` option on the command line.

The settings have the same names as the command line options, with underscores:
`--component-width` becomes `settings.component_width`.

### Dependency graph

With `--collapse-conduits` (or `settings.collapse_conduits = True`), parallel conduits
are bundled, so there is one conduit per dependency between two components instead of
one per pair of ports. This gives a dependency graph of the components. The ports of
bundled conduits are merged into one port, named after the ports it replaces joined
with `__`, so its tooltip lists them. Ports without conduits are left out.

For example, the evolutive controller workflow from
[IMAS-PDS](https://github.com/iterorganization/IMAS-PDS), without this setting:

[![Evolutive controller workflow](examples/imas-pds-evolutive-controller.svg)](https://raw.githubusercontent.com/multiscale/ymmsl2svg/refs/heads/main/examples/imas-pds-evolutive-controller.svg)

And with `--collapse-conduits`:

[![Evolutive controller workflow with collapsed conduits](examples/imas-pds-evolutive-controller-collapsed.svg)](https://raw.githubusercontent.com/multiscale/ymmsl2svg/refs/heads/main/examples/imas-pds-evolutive-controller-collapsed.svg)

## Not supported

ymmsl2svg doesn't support all valid yMMSL configurations: some raise an exception
and no SVG is generated, while for others the generated SVG is incomplete.

An exception is raised for:

- an F_INIT conduit between two components in the same row of components with
  matching timelines;
- F_INIT conduits that form a cycle between groups of components with matching
  timelines.

The SVG is incomplete for:

- a component with matching timelines with more than two other components, and
  matching timelines that form a cycle: components with matching timelines are drawn
  side by side in a row, so each can have at most two such partners next to it. The
  other components with matching timelines are placed elsewhere in the row, and the
  conduits to them run below the components in between;
- O_I and S ports of the model: they are not drawn, and their conduits may be missing
  or wrong (a warning is logged);
- filters: conduits with filters are drawn as normal conduits.

Furthermore, only a single yMMSL file can be drawn: combining several yMMSL files is
not supported.

## Legal

Copyright 2026 ITER Organization. The code in this repository is licensed under the
[Apache-2.0 license](LICENSE.txt)
