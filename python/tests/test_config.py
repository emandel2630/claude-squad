"""Tests for the ported claude_squad.config package.

Faithful port of Go's ``config/config_test.go`` (same cases, same expected
literals), plus byte-exact JSON parity checks against Go's
``json.MarshalIndent(v, "", "  ")`` oracle output and coverage of ``state.go``.

The Go ``TestMain`` initializes the logger before all tests; we replicate that
with a session-scoped autouse fixture pointed at a temp log file.
"""

from __future__ import annotations

import importlib
import os
import re
import stat

import pytest

from claude_squad import config
from claude_squad.config import config as config_mod
from claude_squad.config import state as state_mod


# --- TestMain equivalent: initialize the logger before tests --------------
@pytest.fixture(scope="session", autouse=True)
def _init_logger(tmp_path_factory):
    import claude_squad.log as log

    log.logFileName = str(tmp_path_factory.mktemp("log") / "claudesquad.log")
    log.Initialize(False)
    yield
    log.Close()


# ===========================================================================
# TestGetClaudeCommand
# ===========================================================================
class TestGetClaudeCommand:
    @pytest.fixture(autouse=True)
    def _restore_env(self, monkeypatch):
        # The Go test saves and restores SHELL and PATH; monkeypatch undoes
        # everything automatically after each test.
        yield

    def test_finds_claude_in_path(self, tmp_path, monkeypatch):
        # Create a temporary directory with a mock claude executable.
        claude_path = tmp_path / "claude"
        claude_path.write_text("#!/bin/bash\necho 'mock claude'")
        os.chmod(claude_path, 0o755)

        original_path = os.environ.get("PATH", "")
        monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + original_path)
        monkeypatch.setenv("SHELL", "/bin/bash")

        result = config.GetClaudeCommand()

        assert "claude" in result

    def test_handles_missing_claude_command(self, tmp_path, monkeypatch):
        # Set PATH to a directory that doesn't contain claude.
        monkeypatch.setenv("PATH", str(tmp_path))
        monkeypatch.setenv("SHELL", "/bin/bash")

        with pytest.raises(RuntimeError) as exc:
            config.GetClaudeCommand()

        assert "claude command not found" in str(exc.value)

    def test_handles_empty_shell_environment(self, tmp_path, monkeypatch):
        # Create a temporary directory with a mock claude executable.
        claude_path = tmp_path / "claude"
        claude_path.write_text("#!/bin/bash\necho 'mock claude'")
        os.chmod(claude_path, 0o755)

        original_path = os.environ.get("PATH", "")
        monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + original_path)
        # Unset SHELL -> defaults to /bin/bash.
        monkeypatch.delenv("SHELL", raising=False)

        result = config.GetClaudeCommand()

        assert "claude" in result

    def test_handles_alias_parsing(self):
        # Test core alias formats against the exact regex.
        alias_regex = re.compile(r"(?:aliased to|->|=)\s*([^\s]+)")

        # Standard alias format.
        output = "claude: aliased to /usr/local/bin/claude"
        matches = alias_regex.search(output)
        assert matches is not None
        assert len(matches.groups()) == 1
        assert matches.group(1) == "/usr/local/bin/claude"

        # Direct path (no alias) -> no match.
        output = "/usr/local/bin/claude"
        matches = alias_regex.search(output)
        assert matches is None


# ===========================================================================
# TestDefaultConfig
# ===========================================================================
class TestDefaultConfig:
    def test_creates_config_with_default_values(self):
        cfg = config.DefaultConfig()

        assert cfg is not None
        assert cfg.default_program != ""
        assert cfg.auto_yes is False
        assert cfg.daemon_poll_interval == 1000
        assert cfg.branch_prefix != ""
        assert cfg.branch_prefix.endswith("/")


# ===========================================================================
# TestGetConfigDir
# ===========================================================================
class TestGetConfigDir:
    def test_returns_valid_config_directory(self):
        config_dir = config.GetConfigDir()

        assert config_dir != ""
        assert config_dir.endswith(".claude-squad")
        # Verify it's an absolute path.
        assert os.path.isabs(config_dir)


# ===========================================================================
# TestLoadConfig
# ===========================================================================
class TestLoadConfig:
    def test_returns_default_config_when_file_doesnt_exist(self, tmp_path, monkeypatch):
        # Use a temporary home directory to avoid interfering with real config.
        monkeypatch.setenv("HOME", str(tmp_path))

        cfg = config.LoadConfig()

        assert cfg is not None
        assert cfg.default_program != ""
        assert cfg.auto_yes is False
        assert cfg.daemon_poll_interval == 1000
        assert cfg.branch_prefix != ""

    def test_loads_valid_config_file(self, tmp_path, monkeypatch):
        config_dir = tmp_path / ".claude-squad"
        config_dir.mkdir(parents=True)

        config_path = config_dir / config.ConfigFileName
        config_content = """{
            "default_program": "test-claude",
            "auto_yes": true,
            "daemon_poll_interval": 2000,
            "branch_prefix": "test/"
        }"""
        config_path.write_text(config_content)

        monkeypatch.setenv("HOME", str(tmp_path))

        cfg = config.LoadConfig()

        assert cfg is not None
        assert cfg.default_program == "test-claude"
        assert cfg.auto_yes is True
        assert cfg.daemon_poll_interval == 2000
        assert cfg.branch_prefix == "test/"

    def test_returns_default_config_on_invalid_json(self, tmp_path, monkeypatch):
        config_dir = tmp_path / ".claude-squad"
        config_dir.mkdir(parents=True)

        config_path = config_dir / config.ConfigFileName
        invalid_content = '{"invalid": json content}'
        config_path.write_text(invalid_content)

        monkeypatch.setenv("HOME", str(tmp_path))

        cfg = config.LoadConfig()

        # Should return default config when JSON is invalid.
        assert cfg is not None
        assert cfg.default_program != ""
        assert cfg.auto_yes is False  # Default value
        assert cfg.daemon_poll_interval == 1000  # Default value


# ===========================================================================
# TestGetProgram
# ===========================================================================
class TestGetProgram:
    def test_no_profiles_returns_default_program_as_is(self):
        cfg = config.Config(default_program="/usr/local/bin/claude")
        assert cfg.GetProgram() == "/usr/local/bin/claude"

    def test_profiles_defined_and_default_program_matches_a_profile_name(self):
        cfg = config.Config(
            default_program="claude",
            profiles=[
                config.Profile(name="claude", program="/usr/local/bin/claude"),
                config.Profile(name="aider", program="aider --model ollama_chat/gemma3:1b"),
            ],
        )
        assert cfg.GetProgram() == "/usr/local/bin/claude"

    def test_profiles_defined_but_default_program_does_not_match_any_profile(self):
        cfg = config.Config(
            default_program="some-other-program",
            profiles=[
                config.Profile(name="claude", program="/usr/local/bin/claude"),
            ],
        )
        assert cfg.GetProgram() == "some-other-program"


# ===========================================================================
# TestGetProfiles
# ===========================================================================
class TestGetProfiles:
    def test_no_profiles_returns_single_synthetic_profile(self):
        cfg = config.Config(default_program="/usr/local/bin/claude")
        profiles = cfg.GetProfiles()
        assert len(profiles) == 1
        assert profiles[0].name == "/usr/local/bin/claude"
        assert profiles[0].program == "/usr/local/bin/claude"

    def test_profiles_defined_returns_them_with_default_first(self):
        cfg = config.Config(
            default_program="aider",
            profiles=[
                config.Profile(name="claude", program="/usr/local/bin/claude"),
                config.Profile(name="aider", program="aider --model gemma"),
            ],
        )
        profiles = cfg.GetProfiles()
        assert len(profiles) == 2
        assert profiles[0].name == "aider"
        assert profiles[1].name == "claude"

    def test_profiles_defined_but_default_not_matching_preserves_order(self):
        cfg = config.Config(
            default_program="other",
            profiles=[
                config.Profile(name="claude", program="/usr/local/bin/claude"),
                config.Profile(name="aider", program="aider --model gemma"),
            ],
        )
        profiles = cfg.GetProfiles()
        assert len(profiles) == 2
        assert profiles[0].name == "claude"
        assert profiles[1].name == "aider"


# ===========================================================================
# TestSaveConfig
# ===========================================================================
class TestSaveConfig:
    def test_saves_config_to_file(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))

        test_config = config.Config(
            default_program="test-program",
            auto_yes=True,
            daemon_poll_interval=3000,
            branch_prefix="test-branch/",
        )

        config.SaveConfig(test_config)  # Raises on error.

        # Verify the file was created.
        config_dir = tmp_path / ".claude-squad"
        config_path = config_dir / config.ConfigFileName
        assert config_path.exists()

        # Load and verify the content.
        loaded_config = config.LoadConfig()
        assert loaded_config.default_program == test_config.default_program
        assert loaded_config.auto_yes == test_config.auto_yes
        assert loaded_config.daemon_poll_interval == test_config.daemon_poll_interval
        assert loaded_config.branch_prefix == test_config.branch_prefix


# ===========================================================================
# Byte-exact JSON parity with the Go oracle (json.MarshalIndent(v,"","  "))
# ===========================================================================
class TestJSONParity:
    def test_config_no_profiles_bytes(self):
        cfg = config.Config(
            default_program="claude",
            auto_yes=False,
            daemon_poll_interval=1000,
            branch_prefix="ethan/",
        )
        expected = (
            b'{\n'
            b'  "default_program": "claude",\n'
            b'  "auto_yes": false,\n'
            b'  "daemon_poll_interval": 1000,\n'
            b'  "branch_prefix": "ethan/"\n'
            b'}'
        )
        assert cfg.marshal_indent() == expected

    def test_config_with_profiles_bytes(self):
        cfg = config.Config(
            default_program="claude",
            auto_yes=True,
            daemon_poll_interval=2000,
            branch_prefix="test/",
            profiles=[
                config.Profile(name="claude", program="/usr/local/bin/claude"),
                config.Profile(name="aider", program="aider --model gemma"),
            ],
        )
        expected = (
            b'{\n'
            b'  "default_program": "claude",\n'
            b'  "auto_yes": true,\n'
            b'  "daemon_poll_interval": 2000,\n'
            b'  "branch_prefix": "test/",\n'
            b'  "profiles": [\n'
            b'    {\n'
            b'      "name": "claude",\n'
            b'      "program": "/usr/local/bin/claude"\n'
            b'    },\n'
            b'    {\n'
            b'      "name": "aider",\n'
            b'      "program": "aider --model gemma"\n'
            b'    }\n'
            b'  ]\n'
            b'}'
        )
        assert cfg.marshal_indent() == expected

    def test_config_html_escaping_matches_go(self):
        # Go's encoding/json escapes <, >, & to < > &.
        cfg = config.Config(
            default_program="aider --model a<b>&c",
            auto_yes=False,
            daemon_poll_interval=1000,
            branch_prefix="x/",
        )
        out = cfg.marshal_indent()
        assert b'"default_program": "aider --model a\\u003cb\\u003e\\u0026c"' in out

    def test_profiles_omitted_when_empty(self):
        cfg = config.Config(
            default_program="claude",
            auto_yes=False,
            daemon_poll_interval=1000,
            branch_prefix="x/",
        )
        out = cfg.marshal_indent()
        assert b"profiles" not in out

    def test_state_default_bytes(self):
        st = config.DefaultState()
        expected = (
            b'{\n'
            b'  "help_screens_seen": 0,\n'
            b'  "instances": []\n'
            b'}'
        )
        assert st.marshal_indent() == expected

    def test_state_with_data_bytes(self):
        # Embedded raw instances get re-indented as part of state.json (Go
        # marshals the inner json.RawMessage inline).
        st = config.State(
            help_screens_seen=3,
            instances_data=b'[{"title":"Instance 1"}]',
        )
        expected = (
            b'{\n'
            b'  "help_screens_seen": 3,\n'
            b'  "instances": [\n'
            b'    {\n'
            b'      "title": "Instance 1"\n'
            b'    }\n'
            b'  ]\n'
            b'}'
        )
        assert st.marshal_indent() == expected


# ===========================================================================
# State (state.go) behavioral tests
# ===========================================================================
class TestState:
    def test_default_state(self):
        st = config.DefaultState()
        assert st.GetHelpScreensSeen() == 0
        assert st.GetInstances() == b"[]"

    def test_load_state_missing_writes_default(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))

        st = config.LoadState()
        assert st.GetHelpScreensSeen() == 0
        assert st.GetInstances() == b"[]"

        # Default state was written to disk for next load.
        state_path = tmp_path / ".claude-squad" / config.StateFileName
        assert state_path.exists()

    def test_load_state_corrupt_returns_default_no_overwrite(self, tmp_path, monkeypatch):
        config_dir = tmp_path / ".claude-squad"
        config_dir.mkdir(parents=True)
        state_path = config_dir / config.StateFileName
        corrupt = '{"invalid": json content}'
        state_path.write_text(corrupt)

        monkeypatch.setenv("HOME", str(tmp_path))

        st = config.LoadState()
        assert st.GetHelpScreensSeen() == 0
        # Corrupt file was NOT overwritten.
        assert state_path.read_text() == corrupt

    def test_save_and_load_roundtrip(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))

        st = config.DefaultState()
        st.SetHelpScreensSeen(3)
        st.SaveInstances(b'[{"title":"x"}]')

        reloaded = config.LoadState()
        assert reloaded.GetHelpScreensSeen() == 3
        assert reloaded.GetInstances() == b'[{"title":"x"}]'

    def test_set_help_screens_seen_persists(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))

        st = config.LoadState()
        st.SetHelpScreensSeen(7)
        assert st.GetHelpScreensSeen() == 7

        reloaded = config.LoadState()
        assert reloaded.GetHelpScreensSeen() == 7

    def test_help_screen_bitmask_get_set(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))
        st = config.LoadState()

        # Bitwise OR to set bit 2, AND to test.
        seen = st.GetHelpScreensSeen()
        assert seen & (1 << 2) == 0
        st.SetHelpScreensSeen(seen | (1 << 2))
        assert st.GetHelpScreensSeen() & (1 << 2) != 0

    def test_delete_all_instances_resets_to_empty(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))

        st = config.LoadState()
        st.SaveInstances(b'[{"title":"x"},{"title":"y"}]')
        assert st.GetInstances() == b'[{"title":"x"},{"title":"y"}]'

        st.DeleteAllInstances()
        assert st.GetInstances() == b"[]"

        reloaded = config.LoadState()
        assert reloaded.GetInstances() == b"[]"

    def test_save_state_creates_dir_and_file_mode(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))

        config.SaveState(config.DefaultState())

        config_dir = tmp_path / ".claude-squad"
        state_path = config_dir / config.StateFileName
        assert config_dir.is_dir()
        assert state_path.exists()
        # File mode 0644 (subject to umask; check owner-readable/writable).
        mode = stat.S_IMODE(os.stat(state_path).st_mode)
        assert mode & 0o600 == 0o600


# ===========================================================================
# SaveConfig file mode / round-trip with profiles
# ===========================================================================
class TestSaveConfigProfiles:
    def test_save_config_roundtrip_with_profiles(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOME", str(tmp_path))

        cfg = config.Config(
            default_program="aider",
            auto_yes=False,
            daemon_poll_interval=1000,
            branch_prefix="me/",
            profiles=[
                config.Profile(name="claude", program="/usr/local/bin/claude"),
                config.Profile(name="aider", program="aider --model gemma"),
            ],
        )
        config.SaveConfig(cfg)

        loaded = config.LoadConfig()
        assert loaded.default_program == "aider"
        assert len(loaded.profiles) == 2
        assert loaded.profiles[0].name == "claude"
        assert loaded.profiles[0].program == "/usr/local/bin/claude"
        assert loaded.profiles[1].name == "aider"


# ===========================================================================
# Namespace mirroring smoke checks
# ===========================================================================
def test_namespace_reexports():
    assert config.ConfigFileName == "config.json"
    assert config.StateFileName == "state.json"
    assert config.InstancesFileName == "instances.json"
    assert config.DEFAULT_PROGRAM == "claude"
    assert config_mod.ConfigFileName == "config.json"
    assert state_mod.StateFileName == "state.json"
    # snake_case aliases exist and point at the PascalCase functions.
    assert config.load_config is config.LoadConfig
    assert config.save_config is config.SaveConfig
    assert config.load_state is config.LoadState
