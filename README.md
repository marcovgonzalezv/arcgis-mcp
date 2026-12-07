# arcgis-mcp - MCP Server with Add-In for ArcGIS Pro

`arcgis-mcp` integrates ArcGIS Pro 3.7 and 3.8 with Model Context Protocol (MCP) compatible clients. The project combines an ArcGIS Pro Add-In written in C#, which runs inside ArcGIS Pro, with a Python MCP server built on `MCPServer` (mcp 2.x) that exposes ArcGIS Pro operations as MCP tools through a local Windows Named Pipe.

The MCP includes 170 MCP tools, 74 Add-In commands, 2 MCP resources, and 2 prompt templates.

---

## Overview

- **ArcGIS Pro Add-In**: a C# add-in loaded by ArcGIS Pro. It invokes the ArcGIS Pro SDK inside the ArcGIS Pro process and exposes commands through `\\.\pipe\ArcGisMcpBridge`.
- **Python MCP server**: an MCP server (mcp 2.x, `MCPServer`) that registers the public tools, resources, and prompts. It communicates with the Add-In through the local Named Pipe client.
- **IPC layer**: local transport over a concurrent Named Pipe with length-prefixed JSON messages, structured responses, safe pre-write retries, live geoprocessing progress heartbeats, cancellation, and explicit error metadata.
- **Validation suite**: Python tests, linting, formatting, Add-In compilation, Git whitespace checks, and generated artifact scanning.

The server exposes operations for projects, maps, layers, selections, symbology, layouts, geodatabases, portal metadata, feature services, and geoprocessing.

---

## Requirements

- Windows.
- ArcGIS Pro 3.8.x for the `v0.7.0` prebuilt release (for ArcGIS Pro 3.7, use the `v0.6.0` prebuilt release or build `v0.7.0` from source).
- ArcGIS Pro SDK for .NET with the local ArcGIS Pro SDK assemblies installed (only required when building from source).
- .NET 10 SDK (only required when building from source).
- Python 3.10 or higher.
- Python packages from `python-server/requirements.txt`.
- Development packages from `python-server/requirements-dev.txt` for testing and release validation.

### Release compatibility

| Release | Prebuilt Add-In target | Notes |
| --- | --- | --- |
| `v0.7.0` | ArcGIS Pro 3.8.x | `mcp 2.x` (`MCPServer`), active-map layer resolution (`GpParameterResolver`), concurrent Named Pipe IPC, live GP progress/cancellation (`cancel_job`, `job_result`), and non-blocking `status`. Compatible with 3.7 when built from source (set `desktopVersion="3.7"` in `Config.daml`). |
| `v0.6.0` | ArcGIS Pro 3.7 | Prebuilt binary compiled against ArcGIS Pro 3.7. |

---

## Repository structure

```text
arcgis-mcp/
+- arcgis-addin/
|  +- ArcGisMcpAddin.sln
|  +- ArcGisMcpAddin/
|     +- Config.daml
|     +- Module1.cs
|     +- PipeServer.cs
|     +- Jobs.cs
|     +- CommandHandler.cs
|     +- Commands/
|     +- Images/
+- python-server/
|  +- pyproject.toml
|  +- arcgis_mcp/
|  |  +- __init__.py
|  |  +- __main__.py
|  |  +- server.py
|  |  +- pipe_client.py
|  |  +- jobs.py
|  |  +- tools/
|  |  +- resources/
|  |  +- prompts/
|  +- test_connection.py
|  +- tests/
|  +- requirements.txt
|  +- requirements-dev.txt
+- packaging/
|  +- build_release.ps1
+- docs/
|  +- setup-guide.md
|  +- installation-guide.md
|  +- installation-guide.es.md
|  +- release-checklist.md
+- scripts/
|  +- validate_release.ps1
+- setup.ps1
+- install_addin.ps1
+- README.md
+- CONTRIBUTING.md
+- SECURITY.md
```

---

## ArcGIS Pro Add-In

The Add-In starts the local pipe server when ArcGIS Pro loads the module. Commands execute inside ArcGIS Pro and can access the active project, active map, layers, layouts, geodatabases, portal state, and geoprocessing APIs.

Key Add-In files:

- `arcgis-addin/ArcGisMcpAddin/Module1.cs`: starts and stops the pipe server.
- `arcgis-addin/ArcGisMcpAddin/PipeServer.cs`: manages concurrent local Named Pipe connections and message framing.
- `arcgis-addin/ArcGisMcpAddin/Jobs.cs`: tracks active geoprocessing job progress and cancellation tokens.
- `arcgis-addin/ArcGisMcpAddin/CommandHandler.cs`: routes JSON commands to the implementation modules.
- `arcgis-addin/ArcGisMcpAddin/Commands/`: contains command groups for project, map, data, layouts, symbology, editing, geodatabase, portal, status, and geoprocessing.
- `arcgis-addin/ArcGisMcpAddin/Commands/CoreCommands.cs`: reports the Add-In version, MCP version, command names, and tool capabilities.
- `arcgis-addin/ArcGisMcpAddin/Commands/StatusCommands.cs`: provides non-blocking project, map, layer, and running-job status inspection.
- `arcgis-addin/ArcGisMcpAddin/Commands/GpParameterResolver.cs`: resolves active-map layer and standalone table names to map member references for ArcGIS Pro 3.8 geoprocessing compatibility.

Internal Add-In commands include `status`, `health_check`, `get_capabilities`, `cancel_job`, `list_maps`, `list_layers`, `save_project`, `publish_web_layer`, `stage_service_definition`, `create_map_series`, `job_status`, and `ping`. The `ping` and `job_status` commands are internal IPC infrastructure and are not exposed as public MCP tools.

---

## Python MCP server

The Python server registers the public MCP interface and delegates operations to the Add-In whenever a call to the ArcGIS Pro SDK is required inside the ArcGIS Pro process.

Key server files:

- `python-server/arcgis_mcp/server.py`: `MCPServer` entry point and public registration of tools, resources, and prompts.
- `python-server/arcgis_mcp/pipe_client.py`: Windows Named Pipe client with pre-write retry safety.
- `python-server/arcgis_mcp/jobs.py`: async geoprocessing job coordinator with MCP progress heartbeats, cancellation, and `ARCGIS_MCP_MAX_WAIT_S` polling via `job_result`.
- `python-server/arcgis_mcp/tools/`: MCP tool wrappers grouped by functional area.
- `python-server/arcgis_mcp/resources/`: MCP resources with ArcPy and Add-In SDK references.
- `python-server/arcgis_mcp/prompts/`: MCP templates for ArcPy and Add-In development.
- `python-server/tests/test_operational_contracts.py`: contract tests for tool count, Add-In command coverage, release gates, public documentation, and repository hygiene.

Public MCP tools include `spatial_join`, `query_layer`, `export_all_layouts`, `stage_service_definition`, `run_gp_tool`, `search_arcgis_docs`, `query_feature_service`, `publish_web_layer`, `create_basic_layout`, `export_active_map`, `apply_graduated_symbology`, `save_layer_file`, and `describe_dataset`.

---

## MCP configuration

Register the Python server in an MCP-compatible client.

**Option A — installed entry point (recommended for end users):**

After `pip install arcgis-mcp-server` (or running `setup.ps1`), use the generated console script:

```json
{
  "mcpServers": {
    "arcgis-mcp": {
      "command": "C:/path/to/Scripts/arcgis-mcp-server.exe"
    }
  }
}
```

**Option B — from source (developers):**

```json
{
  "mcpServers": {
    "arcgis-mcp": {
      "command": "python.exe",
      "args": ["-m", "arcgis_mcp"]
    }
  }
}
```

Use the absolute path of the preferred Python executable if `python.exe` is not available on `PATH`.

---

## Installation

### End users (release distribution)

1. Download `ArcGisMcpAddin.esriAddinX`, the `arcgis_mcp_server-*.whl`, and `setup.ps1` from the matching release (`v0.7.0` for ArcGIS Pro 3.8.x, or `v0.6.0` for ArcGIS Pro 3.7).
2. Place the three files in the same folder and run:

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

`setup.ps1` creates a dedicated virtual environment, installs the wheel (requires internet access to PyPI for dependencies), registers the Add-In in ArcGIS Pro, and prints the MCP client configuration. No terminal expertise or build toolchain required.

### Developers (build from source)

Run PowerShell from the repository root:

```powershell
cd C:\path\to\arcgis-mcp
.\install_addin.ps1
```

Then install the Python server as an editable package:

```powershell
cd C:\path\to\arcgis-mcp\python-server
python -m pip install -r requirements-dev.txt
python -m pip install -e .
```

After installing the Add-In, close and reopen ArcGIS Pro to load the current DLL.

For a detailed, step-by-step walkthrough see `docs/installation-guide.md` (English) or `docs/installation-guide.es.md` (Spanish).

### Building a release

Maintainers produce the distributable artifacts with:

```powershell
.\packaging\build_release.ps1
```

This compiles the `.esriAddinX`, builds the wheel, and writes SHA256 checksums into `dist\`.

---

## Running with ArcGIS Pro

1. Open ArcGIS Pro 3.7 or 3.8.
2. Open or create a project.
3. Confirm that `ArcGIS Pro MCP Server Bridge` appears in the Add-In Manager.
4. Open a map view.
5. Confirm that the `ArcGIS MCP` tab is available on the ribbon.
6. Run the connection test:

```powershell
cd C:\path\to\arcgis-mcp\python-server
python test_connection.py
```

Expected result:

```text
SUCCESS: Connected to ArcGIS Pro MCP Bridge.
```

---

## Validation

Run the full release validation from the repository root:

```powershell
.\scripts\validate_release.ps1
```

The release script validates:

- Python linting with Ruff.
- Python formatting with Ruff.
- Pytest and unittest suites.
- Python bytecode compilation.
- Add-In formatting.
- Add-In compilation.
- Git whitespace checks.
- Generated artifact cleanup and scanning.

The GitHub Actions workflow runs the Python-side checks that can run without a local ArcGIS Pro SDK installation.

---

## Security model

The Add-In accepts commands through a local Named Pipe and executes them inside the active ArcGIS Pro session. Run ArcGIS Pro and the MCP server under the same trusted Windows user context. Connect only trusted MCP clients, because the tools can inspect, edit, export, publish, and geoprocess GIS data available to the active ArcGIS Pro project.

See `SECURITY.md` for operational guidelines and vulnerability reporting.

---

## License

This project is distributed under the MIT License. See `LICENSE` for the full text.

---

## Release checklist

Before publishing:

1. Run `.\scripts\validate_release.ps1`.
2. Confirm that `README.md`, `docs/setup-guide.md`, and `docs/release-checklist.md` match the current tool contract.
3. Confirm that there are no generated artifacts.
4. Confirm that no local personal paths or private project data are included.
5. Confirm that `LICENSE` contains the MIT License.
6. Configure the Git author metadata.
7. Configure the GitHub remote.

The detailed checklist is in `docs/release-checklist.md`.
