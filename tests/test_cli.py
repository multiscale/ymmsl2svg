from pathlib import Path

from click.testing import CliRunner

from ymmsl2svg import cli
from ymmsl2svg._settings import Settings, settings

ymmsl_file = Path(__file__).parent / "configurations" / "simple-dispatch.ymmsl"


def test_settings_options(monkeypatch) -> None:
    monkeypatch.setattr(cli, "settings", Settings())  # Keep the global settings
    args = [str(ymmsl_file), "--component-width", "250", "--no-resequence-ports"]
    result = CliRunner().invoke(cli.main, args)
    assert result.exit_code == 0, result.output
    assert cli.settings == Settings(component_width=250, resequence_ports=False)
    assert settings == Settings()
