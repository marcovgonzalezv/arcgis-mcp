using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Threading.Tasks;
using ArcGIS.Desktop.Core;
using ArcGIS.Desktop.Framework.Threading.Tasks;
using ArcGIS.Desktop.Mapping;

namespace ArcGisMcpAddin.Commands
{
    /// <summary>
    /// Consolidated status check returning bridge metadata, active job state,
    /// open project, maps, layers, and standalone tables. Never blocks forever
    /// when ArcGIS Pro's main CIM thread (MCT) is busy.
    /// </summary>
    public static class StatusCommands
    {
        private static readonly TimeSpan ProjectTimeout = TimeSpan.FromSeconds(5);

        public static async Task<object> StatusAsync()
        {
            object? project = null;
            string? projectNote = null;

            var projectTask = QueuedTask.Run<object>(() => ReadProject());
            var finished = await Task.WhenAny(projectTask, Task.Delay(ProjectTimeout));
            if (finished == projectTask)
            {
                project = await projectTask;
            }
            else
            {
                projectNote =
                    $"ArcGIS Pro main thread did not respond within {ProjectTimeout.TotalSeconds:0} s; project details were skipped.";
                _ = projectTask.ContinueWith(
                    t => System.Diagnostics.Debug.WriteLine(
                        $"Delayed status read faulted: {t.Exception?.GetBaseException().Message}"),
                    TaskContinuationOptions.OnlyOnFaulted);
            }

            return new
            {
                mcp_version = CoreCommands.McpVersion,
                addin_version = CoreCommands.AddinVersion,
                arcgis_pro_version = Assembly.GetEntryAssembly()?.GetName().Version?.ToString() ?? "unknown",
                running_job = JobManager.Current(),
                project,
                project_note = projectNote
            };
        }

        private static object ReadProject()
        {
            var current = Project.Current;
            var map = MapView.Active?.Map;

            var layers = new List<object>();
            if (map != null)
            {
                foreach (var layer in map.GetLayersAsFlattenedList())
                {
                    layers.Add(new
                    {
                        name = layer.Name,
                        type = layer.GetType().Name,
                        visible = layer.IsVisible,
                        parent = (layer.Parent as Layer)?.Name
                    });
                }
            }

            return new
            {
                name = current?.Name ?? "",
                path = current?.Path ?? "",
                maps = current?.GetItems<MapProjectItem>().Select(m => m.Name).ToList() ?? new List<string>(),
                active_map = map?.Name ?? "",
                layers,
                tables = map?.StandaloneTables.Select(t => t.Name).ToList() ?? new List<string>()
            };
        }
    }
}
