import itertools
from pathlib import Path

import pytest
import ymmsl
from ymmsl.v0_2 import Configuration, Reference, resolve

from ymmsl2svg import ymmsl2svg
from ymmsl2svg._settings import settings
from ymmsl2svg.model_block import ModelBlock

test_ymmsl_folder = Path(__file__).parent / "configurations"
configuration_files = list(test_ymmsl_folder.glob("*.ymmsl"))
svg_output_folder = Path(__file__).parent.parent / "test_output"


@pytest.fixture(scope="session", autouse=True)
def clear_output_folder():
    for svgfile in svg_output_folder.glob("*.svg"):
        svgfile.unlink()
    yield
    # Write HTML file embedding all images
    (svg_output_folder / "index.html").write_text(gen_index())


def gen_index() -> str:
    html = [
        "<html><head><style>"
        ".flex-grid{"
        "  display:flex;"
        "  flex-wrap:wrap;"
        "  gap:12px;"
        "}"
        ".flex-grid div{"
        "  border:1px solid black;"
        "  padding:5px;"
        "  justify-items: center;"
        "}"
        "</style></head><body>"
        "<h1>Generated SVG for tests</h1>"
        "<div class='flex-grid'>"
    ]
    for srcpath in configuration_files:
        for collapsed in (False, True):
            output = outfile(srcpath, collapsed).name
            html.append(f"<div><h2>{output}</h2>")
            html.append(f"<a href='{output}'><image src='{output}'/></a>")
            html.append("</div>")
    html.append("</div></body></html>")
    return "".join(html)


def _fname(path: Path) -> str:
    return path.name


def outfile(srcpath: Path, collapsed: bool = False) -> Path:
    suffix = "-collapsed" if collapsed else ""
    return svg_output_folder / f"{srcpath.stem}{suffix}.svg"


@pytest.mark.parametrize("collapsed", [False, True], ids=["", "collapsed"])
@pytest.mark.parametrize("path", configuration_files, ids=_fname)
def test_ymmsl2svg(path: Path, collapsed: bool, monkeypatch) -> None:
    monkeypatch.setattr(settings, "collapse_conduits", collapsed)
    svg = ymmsl2svg(path)
    outfile(path, collapsed).write_text(str(svg))


@pytest.mark.parametrize("path", configuration_files, ids=_fname)
def test_idempotent(path: Path) -> None:
    configuration = ymmsl.load_as(Configuration, path)
    resolve(Reference([]), configuration)
    model_block = ModelBlock(configuration.root_model())  # calls calc_layout()
    expected = str(model_block.to_svg())

    for _ in range(3):
        model_block.calc_layout()
        assert str(model_block.to_svg()) == expected


@pytest.mark.parametrize("path", configuration_files, ids=_fname)
def test_port_group_gap(path: Path) -> None:
    """Below each component, the O_I ports are left of the S ports, at least
    settings.port_group_gap apart (between the lanes that the ports are in)."""
    configuration = ymmsl.load_as(Configuration, path)
    resolve(Reference([]), configuration)
    model_block = ModelBlock(configuration.root_model())
    for component in model_block.components.values():
        for group in component.o_i_s_groups:
            if group.o_i_ports and group.s_ports:
                gap = min(p.x for p in group.s_ports) - max(
                    p.x for p in group.o_i_ports
                )
                assert gap >= settings.lane_margin + settings.port_group_gap


@pytest.mark.parametrize("path", configuration_files, ids=_fname)
def test_subtimeline_gap(path: Path) -> None:
    """Below each component, the ports of neighbouring subtimelines are at least
    settings.subtimeline_gap apart (between the lanes that the ports are in)."""
    configuration = ymmsl.load_as(Configuration, path)
    resolve(Reference([]), configuration)
    model_block = ModelBlock(configuration.root_model())
    for component in model_block.components.values():
        groups = [g for g in component.o_i_s_groups if g.o_i_ports or g.s_ports]
        for left, right in itertools.pairwise(groups):
            gap = min(p.x for p in right.o_i_ports + right.s_ports) - max(
                p.x for p in left.o_i_ports + left.s_ports
            )
            assert gap >= settings.lane_margin + settings.subtimeline_gap
