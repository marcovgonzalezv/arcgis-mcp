import ast
import importlib
import io
import pathlib
import re
import sys
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[2]
PYTHON_SERVER = PROJECT_ROOT / "python-server"

sys.path.insert(0, str(PYTHON_SERVER))

test_connection = importlib.import_module("test_connection")
safety = importlib.import_module("arcgis_mcp.tools.safety")


class FailingClient:
    def send_command(self, command, timeout_ms=5000):
        raise TimeoutError("pipe unavailable")


class AccessDeniedClient:
    def send_command(self, command, timeout_ms=5000):
        raise OSError(
            "Windows IPC error communicating with ArcGIS Pro: Acceso denegado. (Code 5)"
        )


class OperationalContractsTest(unittest.TestCase):
    def test_mcp_tool_registry_matches_public_contract(self):
        server = PYTHON_SERVER / "arcgis_mcp" / "server.py"
        tree = ast.parse(server.read_text(encoding="utf-8"))

        tools = []
        resources = []
        prompts = []
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            decorators = [ast.unparse(item) for item in node.decorator_list]
            if any(item.startswith("mcp.tool") for item in decorators):
                tools.append(node.name)
            if any(item.startswith("mcp.resource") for item in decorators):
                resources.append(node.name)
            if any(item.startswith("mcp.prompt") for item in decorators):
                prompts.append(node.name)

        self.assertEqual(170, len(tools))
        self.assertEqual(2, len(resources))
        self.assertEqual(2, len(prompts))
        self.assertIn("status", tools)
        self.assertIn("cancel_job", tools)
        self.assertIn("job_result", tools)
        self.assertIn("spatial_join", tools)
        self.assertIn("query_layer", tools)
        self.assertIn("export_all_layouts", tools)
        self.assertIn("check_license", tools)
        self.assertIn("insert_features", tools)
        self.assertIn("slope", tools)
        self.assertIn("find_routes", tools)
        self.assertIn("package_project", tools)
        self.assertIn("geocode_addresses", tools)

    def test_addin_command_registry_matches_handler_cases(self):
        core = (
            PROJECT_ROOT
            / "arcgis-addin"
            / "ArcGisMcpAddin"
            / "Commands"
            / "CoreCommands.cs"
        ).read_text(encoding="utf-8")
        handler = (
            PROJECT_ROOT / "arcgis-addin" / "ArcGisMcpAddin" / "CommandHandler.cs"
        ).read_text(encoding="utf-8")

        command_block = re.search(
            r"CommandNames\s*\{.*?new List<string>\s*\{(?P<body>.*?)\};",
            core,
            re.DOTALL,
        )
        tool_block = re.search(
            r"ToolNames\s*\{.*?Concat\(new\[\]\s*\{(?P<body>.*?)\}\)",
            core,
            re.DOTALL,
        )
        self.assertIsNotNone(command_block)
        self.assertIsNotNone(tool_block)

        addin_commands = set(re.findall(r'"([a-z0-9_]+)"', command_block.group("body")))
        python_wrappers = set(re.findall(r'"([a-z0-9_]+)"', tool_block.group("body")))
        handler_cases = set(re.findall(r'case "([a-z0-9_]+)":', handler))
        public_tools = (addin_commands - {"ping", "job_status"}) | python_wrappers

        self.assertEqual(74, len(addin_commands))
        self.assertEqual(addin_commands, handler_cases)
        self.assertIn("ping", addin_commands)
        self.assertIn("job_status", addin_commands)
        self.assertIn("status", addin_commands)
        self.assertIn("cancel_job", addin_commands)
        self.assertIn("job_result", python_wrappers)
        self.assertIn("spatial_join", python_wrappers)
        self.assertNotIn("spatial_join", addin_commands)
        self.assertIn("stage_service_definition", addin_commands)
        self.assertIn("query_layer", addin_commands)
        self.assertIn("export_all_layouts", addin_commands)
        self.assertIn("check_license", addin_commands)
        self.assertIn("insert_features", addin_commands)
        self.assertIn("set_camera_3d", addin_commands)
        self.assertEqual(170, len(public_tools))

    def test_public_files_do_not_contain_local_paths_or_ai_branding(self):
        blocked_terms = [
            "C:" + "\\" + "Users" + "\\" + "mar" + "co",
            "One" + "Drive",
            "Docu" + "mentos",
            "Co" + "dex",
            "2026" + "-05" + "-30",
            "Chat" + "GPT",
            "Clau" + "de",
            "Co" + "pilot",
            "Anti" + "gravity",
            "inteligencia " + "artificial",
            "artificial " + "intelligence",
            "ai " + "agents",
            "ai " + "assistants",
        ]
        blocked = re.compile(
            "|".join(re.escape(term) for term in blocked_terms),
            re.IGNORECASE,
        )
        checked_suffixes = {
            ".cs",
            ".csproj",
            ".daml",
            ".md",
            ".py",
            ".ps1",
            ".json",
            ".ini",
        }
        offenders = []
        for path in PROJECT_ROOT.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in checked_suffixes:
                continue
            if any(
                part in {"bin", "obj", "__pycache__", ".git"} for part in path.parts
            ):
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            if blocked.search(text):
                offenders.append(str(path.relative_to(PROJECT_ROOT)))

        self.assertEqual([], offenders)

    def test_github_actions_uses_development_requirements(self):
        workflow = (PROJECT_ROOT / ".github" / "workflows" / "python-ci.yml").read_text(
            encoding="utf-8"
        )
        dev_requirements = (PYTHON_SERVER / "requirements-dev.txt").read_text(
            encoding="utf-8"
        )

        self.assertIn("requirements-dev.txt", workflow)
        self.assertIn("python -m pytest -q", workflow)
        self.assertIn("python -m unittest discover -s tests -v", workflow)
        self.assertIn("git diff --check", workflow)
        self.assertIn("-r requirements.txt", dev_requirements)
        self.assertIn("pytest", dev_requirements)
        self.assertIn("ruff", dev_requirements)

    def test_public_docs_match_tool_and_command_counts(self):
        docs = "\n".join(
            [
                (PROJECT_ROOT / "README.md").read_text(encoding="utf-8"),
                (PROJECT_ROOT / "docs" / "release-checklist.md").read_text(
                    encoding="utf-8"
                ),
            ]
        )

        self.assertNotIn("66 tools", docs)
        self.assertNotIn("55 commands", docs)
        self.assertIn("170 MCP tools", docs)
        self.assertIn("74 Add-In commands", docs)

    def test_destructive_geoprocessing_requires_explicit_opt_in(self):
        with self.assertRaises(safety.DestructiveOperationBlocked):
            safety.guard_destructive_tool("Delete_management")

        safety.guard_destructive_tool("Buffer_analysis")
        safety.guard_destructive_tool("Delete_management", allow_delete=True)

        addin_source = (
            PROJECT_ROOT
            / "arcgis-addin"
            / "ArcGisMcpAddin"
            / "Commands"
            / "GeoprocessingCommands.cs"
        ).read_text(encoding="utf-8")
        self.assertIn("ARCGIS_MCP_ALLOW_DELETE", addin_source)
        self.assertIn("IsDestructiveTool", addin_source)

    def test_release_script_runs_core_validation_steps(self):
        source = (PROJECT_ROOT / "scripts" / "validate_release.ps1").read_text(
            encoding="utf-8"
        )

        required_snippets = [
            'Invoke-Native "python" @("-m", "ruff", "check", ".", "--no-cache")',
            'Invoke-Native "python" @("-m", "ruff", "format", ".", "--check", "--no-cache")',
            'Invoke-Native "python" @("-m", "pytest", "-q")',
            'Invoke-Native "python" @("-m", "unittest", "discover", "-s", "tests", "-v")',
            'Invoke-Native "python" @("-m", "compileall", "-q", $PythonServer)',
            'Invoke-Native "dotnet" @("format", $SolutionFile, "--verify-no-changes"',
            'Invoke-Native "dotnet" @("build", $SolutionFile)',
            'Invoke-Native "git" @("diff", "--check")',
            'Invoke-Native "git" @("diff", "--cached", "--check")',
            "Generated artifact scan",
        ]

        for snippet in required_snippets:
            self.assertIn(snippet, source)

    def test_python_modules_do_not_keep_unused_imports(self):
        allowed_reexport_modules = {
            PYTHON_SERVER / "arcgis_mcp" / "tools" / "__init__.py",
            PYTHON_SERVER / "arcgis_mcp" / "prompts" / "__init__.py",
            PYTHON_SERVER / "arcgis_mcp" / "resources" / "__init__.py",
        }
        offenders = []

        for path in PYTHON_SERVER.rglob("*.py"):
            if path in allowed_reexport_modules:
                continue
            if any(
                part in {"build", "dist", "__pycache__"} or part.endswith(".egg-info")
                for part in path.parts
            ):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            imports = {}
            used_names = set()

            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        imports[alias.asname or alias.name.split(".")[0]] = node.lineno
                elif isinstance(node, ast.ImportFrom):
                    for alias in node.names:
                        if alias.name != "*":
                            imports[alias.asname or alias.name] = node.lineno
                elif isinstance(node, ast.Name):
                    used_names.add(node.id)

            for name, line in imports.items():
                if name not in used_names:
                    rel_path = path.relative_to(PROJECT_ROOT)
                    offenders.append(f"{rel_path}:{line}:{name}")

        self.assertEqual([], sorted(offenders))

    def test_timeout_report_is_cp1252_safe(self):
        buffer = io.BytesIO()
        stream = io.TextIOWrapper(buffer, encoding="cp1252", errors="strict")

        try:
            with (
                patch.object(
                    test_connection, "ArcGisPipeClient", return_value=FailingClient()
                ),
                redirect_stdout(stream),
            ):
                self.assertFalse(test_connection.test_connection())
            stream.flush()
        finally:
            stream.detach()

    def test_access_denied_report_explains_permission_mismatch(self):
        stream = io.StringIO()

        with (
            patch.object(
                test_connection, "ArcGisPipeClient", return_value=AccessDeniedClient()
            ),
            redirect_stdout(stream),
        ):
            self.assertFalse(test_connection.test_connection())

        output = stream.getvalue()
        self.assertIn("Access denied troubleshooting", output)
        self.assertIn("same permission level", output)

    def test_python_client_keeps_named_pipe_in_byte_mode(self):
        source = (PYTHON_SERVER / "arcgis_mcp" / "pipe_client.py").read_text(
            encoding="utf-8"
        )

        self.assertNotIn("PIPE_READMODE_MESSAGE", source)

    def test_pipe_server_does_not_query_unsupported_length(self):
        source = (
            PROJECT_ROOT / "arcgis-addin" / "ArcGisMcpAddin" / "PipeServer.cs"
        ).read_text(encoding="utf-8")

        self.assertNotIn("pipeStream.Length", source)
        self.assertIn("ReadExactlyAsync", source)
        self.assertIn("MaxAllowedServerInstances", source)

    def test_addin_does_not_use_silent_catches(self):
        offenders = []
        for path in (PROJECT_ROOT / "arcgis-addin").rglob("*.cs"):
            source = path.read_text(encoding="utf-8")
            if re.search(r"catch\s*\{\s*\}", source):
                offenders.append(str(path.relative_to(PROJECT_ROOT)))

        self.assertEqual([], offenders)

    def test_python_client_does_not_silence_cleanup_errors(self):
        source = (PYTHON_SERVER / "arcgis_mcp" / "pipe_client.py").read_text(
            encoding="utf-8"
        )

        self.assertNotRegex(source, r"except\s*:")
        self.assertNotRegex(source, r"except\s+Exception\s*:\s*pass")
        self.assertIn("warnings.warn", source)

    def test_map_status_does_not_emit_non_finite_json_numbers(self):
        source = (
            PROJECT_ROOT
            / "arcgis-addin"
            / "ArcGisMcpAddin"
            / "Commands"
            / "MapCommands.cs"
        ).read_text(encoding="utf-8")

        self.assertIn("SafeDouble", source)
        self.assertIn("double.IsFinite", source)
        self.assertNotIn("x = activeView.Camera.X", source)

    def test_addin_project_targets_local_arcgis_sdk_layout(self):
        project = (
            PROJECT_ROOT / "arcgis-addin" / "ArcGisMcpAddin" / "ArcGisMcpAddin.csproj"
        )
        source = project.read_text(encoding="utf-8")

        self.assertIn("<TargetFramework>net10.0-windows</TargetFramework>", source)
        self.assertIn(r"bin\Extensions\Core\ArcGIS.Desktop.Core.dll", source)
        self.assertIn(r"bin\Extensions\Mapping\ArcGIS.Desktop.Mapping.dll", source)
        self.assertIn(
            r"bin\Extensions\Geoprocessing\ArcGIS.Desktop.GeoProcessing.dll",
            source,
        )
        self.assertIn(r"bin\Extensions\Layout\ArcGIS.Desktop.Layouts.dll", source)

    def test_addin_manifest_version_matches_reported_version(self):
        core = (
            PROJECT_ROOT
            / "arcgis-addin"
            / "ArcGisMcpAddin"
            / "Commands"
            / "CoreCommands.cs"
        ).read_text(encoding="utf-8")
        daml = (
            PROJECT_ROOT / "arcgis-addin" / "ArcGisMcpAddin" / "Config.daml"
        ).read_text(encoding="utf-8")

        addin_version = re.search(r'AddinVersion = "([^"]+)"', core)
        mcp_version = re.search(r'McpVersion = "([^"]+)"', core)
        manifest_version = re.search(r'version="([^"]+)"', daml)
        init_source = (PYTHON_SERVER / "arcgis_mcp" / "__init__.py").read_text(
            encoding="utf-8"
        )
        pyproject_source = (PYTHON_SERVER / "pyproject.toml").read_text(
            encoding="utf-8"
        )
        pkg_version = re.search(r'__version__ = "([^"]+)"', init_source)
        toml_version = re.search(
            r'^version = "([^"]+)"', pyproject_source, re.MULTILINE
        )

        self.assertIsNotNone(addin_version)
        self.assertIsNotNone(mcp_version)
        self.assertIsNotNone(manifest_version)
        self.assertIsNotNone(pkg_version)
        self.assertIsNotNone(toml_version)
        self.assertEqual(addin_version.group(1), manifest_version.group(1))
        self.assertEqual(addin_version.group(1), mcp_version.group(1))
        self.assertEqual(addin_version.group(1), pkg_version.group(1))
        self.assertEqual(addin_version.group(1), toml_version.group(1))

    def test_addin_resolves_map_layer_parameters_for_pro_38_geoprocessing(self):
        commands_dir = PROJECT_ROOT / "arcgis-addin" / "ArcGisMcpAddin" / "Commands"
        resolver = (commands_dir / "GpParameterResolver.cs").read_text(encoding="utf-8")
        gp_cmds = (commands_dir / "GeoprocessingCommands.cs").read_text(
            encoding="utf-8"
        )
        layer_io = (commands_dir / "LayerIoCommands.cs").read_text(encoding="utf-8")
        symbology = (commands_dir / "SymbologyCommands.cs").read_text(encoding="utf-8")

        self.assertIn("GetStandaloneTablesAsFlattenedList", resolver)
        self.assertIn("GpParameterResolver.ResolveAsync(parameters)", gp_cmds)
        self.assertEqual(3, layer_io.count("GpParameterResolver.ResolveAsync("))
        self.assertEqual(2, symbology.count("GpParameterResolver.ResolveAsync("))

    def test_installer_uses_runtime_specific_build_output(self):
        source = (PROJECT_ROOT / "install_addin.ps1").read_text(encoding="utf-8")

        self.assertIn(r"ArcGisMcpAddin\bin\Debug\win-x64", source)
        self.assertIn("Build output directory was not found", source)
        self.assertIn("BuildPackagePath", source)
        self.assertIn("MSBuild Add-In package was not found", source)
        self.assertIn("ArcGisMcpAddin.esriAddinX", source)
        self.assertNotIn("Compress-Archive", source)
        self.assertIn("FallbackDocumentsFolder", source)


if __name__ == "__main__":
    unittest.main()
