from pathlib import Path

from click.testing import CliRunner

from ymmsl2svg import cli
from ymmsl2svg.settings import Settings, settings

ymmsl_file = Path(__file__).parent / "configurations" / "simple-dispatch.ymmsl"


def test_settings_options(monkeypatch) -> None:
    monkeypatch.setattr(cli, "settings", Settings())  # Keep the global settings
    args = [str(ymmsl_file), "--component-width", "250", "--no-resequence-ports"]
    result = CliRunner().invoke(cli.main, args)
    assert result.exit_code == 0, result.output
    assert cli.settings == Settings(component_width=250, resequence_ports=False)
    assert settings == Settings()


two_models = """
ymmsl_version: v0.2

models:
  model_a:
    components:
      component_a:
        description: Component a
        ports:
          o_f: output
  model_b:
    components:
      component_b:
        description: Component b
        ports:
          o_f: output
"""


def test_multiple_files(tmp_path) -> None:
    settings_file = tmp_path / "settings.ymmsl"
    settings_file.write_text("ymmsl_version: v0.2\n\nsettings:\n  first.x: 1\n")
    result = CliRunner().invoke(cli.main, [str(ymmsl_file), str(settings_file)])
    assert result.exit_code == 0, result.output
    assert "<svg" in result.output


def test_model_option(tmp_path) -> None:
    models_file = tmp_path / "models.ymmsl"
    models_file.write_text(two_models)

    # Without --model, it's ambiguous which model to draw
    result = CliRunner().invoke(cli.main, [str(models_file)])
    assert "Multiple models were found" in str(result.exception)

    result = CliRunner().invoke(cli.main, [str(models_file), "--model", "model_b"])
    assert result.exit_code == 0, result.output
    assert "component_b" in result.output
    assert "component_a" not in result.output

    result = CliRunner().invoke(cli.main, [str(models_file), "-m", "model_c"])
    assert '"model_c" could not be found' in str(result.exception)
