using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using ArcGIS.Desktop.Core.Geoprocessing;
using ArcGIS.Desktop.Framework.Threading.Tasks;
using ArcGIS.Desktop.Mapping;

namespace ArcGisMcpAddin.Commands
{
    /// <summary>
    /// ArcGIS Pro 3.8: Geoprocessing.ExecuteToolAsync no longer resolves plain layer names
    /// against the active map when invoked from the add-in pipe (ERROR 000732).
    /// This helper replaces any parameter that exactly matches a layer or standalone table
    /// name in the active map with the map member itself, so MakeValueArray emits a
    /// reference GP can resolve (and selection/definition queries are honoured).
    /// Parameters that are not map member names (paths, distances, SQL, etc.) pass through unchanged.
    /// </summary>
    public static class GpParameterResolver
    {
        public static Task<IReadOnlyList<string>> ResolveAsync(IEnumerable<string> parameters)
        {
            var input = (parameters ?? Enumerable.Empty<string>()).ToArray();
            return QueuedTask.Run<IReadOnlyList<string>>(() =>
            {
                var map = MapView.Active?.Map;
                if (map == null || input.Length == 0)
                {
                    return Geoprocessing.MakeValueArray(input.Cast<object>().ToArray());
                }

                var members = new List<MapMember>();
                members.AddRange(map.GetLayersAsFlattenedList().Where(l => l is not GroupLayer));
                members.AddRange(map.GetStandaloneTablesAsFlattenedList());

                var resolved = new object[input.Length];
                for (int i = 0; i < input.Length; i++)
                {
                    string? value = input[i];
                    MapMember? match = null;
                    if (!string.IsNullOrWhiteSpace(value))
                    {
                        match = members.FirstOrDefault(m => m.Name.Equals(value, StringComparison.Ordinal))
                             ?? members.FirstOrDefault(m => m.Name.Equals(value, StringComparison.OrdinalIgnoreCase));
                    }
                    resolved[i] = (object?)match ?? value ?? string.Empty;
                }

                return Geoprocessing.MakeValueArray(resolved);
            });
        }

        public static Task<IReadOnlyList<string>> ResolveAsync(params string[] parameters)
            => ResolveAsync((IEnumerable<string>)parameters);
    }
}
