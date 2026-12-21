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


# From docs/source/examples/nested_rdmc.ymmsl in MUSCLE3
nested_model = """
ymmsl_version: v0.2

models:
  reaction_diffusion:
    ports:
      f_init: settings_in
      o_f: final_state_out
    components:
      macro:
        ports:
          o_i: state_out
          s: state_in
          o_f: final_state_out
        description: The macro model implements the diffusion process.
      micro:
        ports:
          f_init: initial_state
          o_f: final_state
        description: The micro model implements the reaction process.
    conduits:
      settings_in: macro.muscle_settings_in
      macro.final_state_out: final_state_out
      macro.state_out: micro.initial_state
      micro.final_state: macro.state_in
  rduq:
    components:
      uncertain_model:
        ports:
          f_init: settings_in
          o_f: final_state_out
        description: A model with uncertain parameters to apply UQ to.
        implementation: reaction_diffusion
"""


def test_model_option_nested(tmp_path) -> None:
    models_file = tmp_path / "models.ymmsl"
    models_file.write_text(nested_model)

    args = [str(models_file), "--model", "reaction_diffusion"]
    result = CliRunner().invoke(cli.main, args)
    assert result.exit_code == 0, result.output
    assert "component-macro" in result.output
